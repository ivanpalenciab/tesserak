package auditoria

import (
	"bytes"
	"crypto/rand"
	"encoding/hex"
	"encoding/json"
	"io"
	"log"
	"net/http"
	"strconv"
	"strings"
	"time"

	"github.com/gin-gonic/gin"
	"gorm.io/gorm"

	"tesserak/backend/internal/auth"
)

const maxCapturedBodyBytes = 32 * 1024

var sensitiveKeys = map[string]struct{}{
	"password":       {},
	"password_hash":  {},
	"contrasena":     {},
	"key":            {},
	"api_key":        {},
	"token":          {},
	"access_token":   {},
	"refresh_token":  {},
	"secret":         {},
	"authorization":  {},
	"jwt_secret":     {},
	"nueva_password": {},
}

type responseCaptureWriter struct {
	gin.ResponseWriter
	body bytes.Buffer
}

func (w *responseCaptureWriter) Write(b []byte) (int, error) {
	if w.body.Len() < maxCapturedBodyBytes {
		remaining := maxCapturedBodyBytes - w.body.Len()
		if len(b) > remaining {
			w.body.Write(b[:remaining])
		} else {
			w.body.Write(b)
		}
	}
	return w.ResponseWriter.Write(b)
}

// Middleware registra en auditoria_eventos todas las mutaciones (POST/PATCH/PUT/DELETE)
// y los rechazos de autenticación/autorización (401/403) originados en la plataforma interna.
func Middleware(db *gorm.DB) gin.HandlerFunc {
	return func(c *gin.Context) {
		requestID := strings.TrimSpace(c.GetHeader("X-Request-ID"))
		if requestID == "" {
			requestID = newRequestID()
		}
		c.Header("X-Request-ID", requestID)

		path := c.Request.URL.Path
		method := c.Request.Method

		// El Control Plane (backoffice) usa su propia tabla plataforma_auditoria.
		if db == nil || strings.HasPrefix(path, "/api/v1/backoffice") || method == http.MethodOptions {
			c.Next()
			return
		}

		isMutation := method == http.MethodPost || method == http.MethodPatch || method == http.MethodPut || method == http.MethodDelete

		var reqBodyBytes []byte
		if isMutation && c.Request.Body != nil {
			limited, err := io.ReadAll(io.LimitReader(c.Request.Body, maxCapturedBodyBytes+1))
			if err == nil {
				reqBodyBytes = limited
				c.Request.Body = io.NopCloser(bytes.NewReader(limited))
			}
		}

		capWriter := &responseCaptureWriter{ResponseWriter: c.Writer}
		c.Writer = capWriter

		start := time.Now()
		c.Next()
		durMs := int32(time.Since(start).Milliseconds())
		if durMs < 0 {
			durMs = 0
		}

		statusCode := c.Writer.Status()
		if !isMutation && statusCode != http.StatusUnauthorized && statusCode != http.StatusForbidden {
			return
		}

		var empresaID *int32
		var sucursalID *int32
		var usuarioID *int64
		if claims, ok := auth.ClaimsFromContext(c); ok && claims != nil {
			eid := claims.EmpresaID
			uid := claims.Sub
			empresaID = &eid
			usuarioID = &uid
			if claims.SucursalID > 0 {
				sid := claims.SucursalID
				sucursalID = &sid
			}
		}

		var entidadID *int64
		if idStr := c.Param("id"); idStr != "" {
			if parsed, err := strconv.ParseInt(idStr, 10, 64); err == nil && parsed > 0 {
				entidadID = &parsed
			}
		}

		var errorCode *string
		var respMeta map[string]any
		if capWriter.body.Len() > 0 {
			var parsed map[string]any
			if err := json.Unmarshal(capWriter.body.Bytes(), &parsed); err == nil {
				if errObj, ok := parsed["error"].(map[string]any); ok {
					if codeStr, ok := errObj["code"].(string); ok && strings.TrimSpace(codeStr) != "" {
						cVal := strings.TrimSpace(codeStr)
						errorCode = &cVal
					}
				}
				if entidadID == nil {
					if idFloat, ok := parsed["id"].(float64); ok && idFloat > 0 {
						idVal := int64(idFloat)
						entidadID = &idVal
					}
				}
				if empresaID == nil {
					if uObj, ok := parsed["usuario"].(map[string]any); ok {
						if eidF, ok := uObj["empresa_id"].(float64); ok && eidF > 0 {
							v := int32(eidF)
							empresaID = &v
						}
						if uidF, ok := uObj["id"].(float64); ok && uidF > 0 {
							v := int64(uidF)
							usuarioID = &v
						}
					}
				}
				respMeta = map[string]any{}
				if cons, ok := parsed["consecutivo"].(string); ok && cons != "" {
					respMeta["consecutivo"] = cons
				}
				if est, ok := parsed["estado"].(string); ok && est != "" {
					respMeta["estado"] = est
				}
			}
		}

		detalle := map[string]any{}
		if len(reqBodyBytes) > 0 && len(reqBodyBytes) <= maxCapturedBodyBytes {
			var reqParsed any
			if err := json.Unmarshal(reqBodyBytes, &reqParsed); err == nil {
				detalle["request"] = sanitizeValue(reqParsed)
			}
		}
		if len(respMeta) > 0 {
			detalle["response"] = respMeta
		}
		detalleBytes, err := json.Marshal(detalle)
		if err != nil {
			detalleBytes = []byte("{}")
		}

		ip := truncatePtr(c.ClientIP(), 64)
		ua := truncatePtr(c.Request.UserAgent(), 255)
		idemKey := truncatePtr(c.GetHeader("Idempotency-Key"), 120)
		canal := "WEB_APP"

		ev := AuditoriaEvento{
			EmpresaID:      empresaID,
			SucursalID:     sucursalID,
			UsuarioID:      usuarioID,
			Origen:         OrigenPlataformaWeb,
			CanalDetalle:   &canal,
			Accion:         inferAccion(method, path, statusCode),
			EntidadTipo:    inferEntidadTipo(path),
			EntidadID:      entidadID,
			IdempotencyKey: idemKey,
			RequestID:      truncate(requestID, 64),
			MetodoHTTP:     method,
			Ruta:           truncate(path, 255),
			StatusCode:     int16(statusCode),
			Exitoso:        statusCode >= 200 && statusCode < 400,
			ErrorCode:      errorCode,
			DuracionMs:     durMs,
			IPOrigen:       ip,
			UserAgent:      ua,
			DetalleJSON:    detalleBytes,
		}

		if err := db.Create(&ev).Error; err != nil {
			log.Printf("auditoria: error guardando evento (%s %s): %v", method, path, err)
		}
	}
}

func inferAccion(method, path string, statusCode int) string {
	if strings.HasPrefix(path, "/api/v1/auth") {
		return "AUTH"
	}
	if statusCode == http.StatusUnauthorized || statusCode == http.StatusForbidden {
		return "REQUEST_ERROR"
	}
	switch method {
	case http.MethodPost:
		return "CREATE"
	case http.MethodPatch, http.MethodPut:
		return "UPDATE"
	case http.MethodDelete:
		return "DELETE"
	default:
		return "REQUEST_ERROR"
	}
}

func inferEntidadTipo(path string) string {
	trimmed := strings.TrimPrefix(path, "/api/v1/")
	parts := strings.Split(strings.Trim(trimmed, "/"), "/")
	if len(parts) == 0 || parts[0] == "" {
		return "sistema"
	}
	return truncate(strings.ToLower(parts[0]), 60)
}

func sanitizeValue(v any) any {
	switch val := v.(type) {
	case map[string]any:
		out := make(map[string]any, len(val))
		for k, item := range val {
			if _, isSensitive := sensitiveKeys[strings.ToLower(strings.TrimSpace(k))]; isSensitive {
				out[k] = "[REDACTED]"
			} else {
				out[k] = sanitizeValue(item)
			}
		}
		return out
	case []any:
		out := make([]any, len(val))
		for i, item := range val {
			out[i] = sanitizeValue(item)
		}
		return out
	default:
		return v
	}
}

func newRequestID() string {
	buf := make([]byte, 16)
	if _, err := rand.Read(buf); err != nil {
		return strconv.FormatInt(time.Now().UTC().UnixNano(), 10)
	}
	return hex.EncodeToString(buf)
}

func truncate(s string, maxLen int) string {
	s = strings.TrimSpace(s)
	if len(s) > maxLen {
		return s[:maxLen]
	}
	return s
}

func truncatePtr(s string, maxLen int) *string {
	v := truncate(s, maxLen)
	if v == "" {
		return nil
	}
	return &v
}
