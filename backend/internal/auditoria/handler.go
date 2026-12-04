package auditoria

import (
	"net/http"
	"strconv"
	"strings"
	"time"

	"github.com/gin-gonic/gin"
	"gorm.io/gorm"

	"tesserak/backend/internal/auth"
	"tesserak/backend/internal/httpx"
)

type Handler struct {
	db             *gorm.DB
	authMiddleware gin.HandlerFunc
}

func NewHandler(db *gorm.DB, authMiddleware gin.HandlerFunc) *Handler {
	return &Handler{db: db, authMiddleware: authMiddleware}
}

// RegisterRoutes expone GET /api/v1/auditoria (exclusivo ADMINISTRADOR) para consultar
// la línea de tiempo unificada de cambios de plataforma interna y API externa.
func (h *Handler) RegisterRoutes(rg *gin.RouterGroup) {
	g := rg.Group("/auditoria")
	if h.authMiddleware != nil {
		g.Use(h.authMiddleware, auth.RequireAdmin())
	} else {
		g.Use(auth.RequireAdmin())
	}
	g.GET("", h.listar)
}

func (h *Handler) listar(c *gin.Context) {
	claims, ok := auth.ClaimsFromContext(c)
	if !ok {
		httpx.RespondError(c, auth.ErrNoAutenticado)
		return
	}

	page, _ := strconv.Atoi(c.DefaultQuery("page", "1"))
	if page < 1 {
		page = 1
	}
	pageSize, _ := strconv.Atoi(c.DefaultQuery("page_size", "20"))
	if pageSize < 1 {
		pageSize = 20
	}
	if pageSize > 100 {
		pageSize = 100
	}

	q := h.db.WithContext(c.Request.Context()).
		Model(&AuditoriaEvento{}).
		Where("empresa_id = ?", claims.EmpresaID)

	if origen := strings.TrimSpace(c.Query("origen")); origen != "" {
		q = q.Where("origen = ?", strings.ToUpper(origen))
	}
	if entidad := strings.TrimSpace(c.Query("entidad_tipo")); entidad != "" {
		q = q.Where("lower(entidad_tipo) = ?", strings.ToLower(entidad))
	}
	if entIDStr := strings.TrimSpace(c.Query("entidad_id")); entIDStr != "" {
		if entID, err := strconv.ParseInt(entIDStr, 10, 64); err == nil && entID > 0 {
			q = q.Where("entidad_id = ?", entID)
		}
	}
	if accion := strings.TrimSpace(c.Query("accion")); accion != "" {
		q = q.Where("accion = ?", strings.ToUpper(accion))
	}
	if reqID := strings.TrimSpace(c.Query("request_id")); reqID != "" {
		q = q.Where("request_id = ?", reqID)
	}
	if exitosoStr := strings.TrimSpace(c.Query("exitoso")); exitosoStr != "" {
		if b, err := strconv.ParseBool(exitosoStr); err == nil {
			q = q.Where("exitoso = ?", b)
		}
	}
	if desde := strings.TrimSpace(c.Query("fecha_desde")); desde != "" {
		if t, err := time.Parse("2006-01-02", desde[:min(10, len(desde))]); err == nil {
			q = q.Where("created_at >= ?", t.UTC())
		}
	}
	if hasta := strings.TrimSpace(c.Query("fecha_hasta")); hasta != "" {
		if t, err := time.Parse("2006-01-02", hasta[:min(10, len(hasta))]); err == nil {
			q = q.Where("created_at < ?", t.UTC().Add(24*time.Hour))
		}
	}

	var total int64
	if err := q.Count(&total).Error; err != nil {
		httpx.RespondError(c, err)
		return
	}

	var items []AuditoriaEvento
	if err := q.Order("created_at DESC, id DESC").
		Offset((page - 1) * pageSize).
		Limit(pageSize).
		Find(&items).Error; err != nil {
		httpx.RespondError(c, err)
		return
	}

	c.JSON(http.StatusOK, gin.H{
		"data":      items,
		"page":      page,
		"page_size": pageSize,
		"total":     total,
	})
}
