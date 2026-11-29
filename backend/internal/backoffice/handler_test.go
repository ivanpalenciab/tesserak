package backoffice

import (
	"bytes"
	"net/http"
	"net/http/httptest"
	"testing"
	"time"

	"github.com/gin-gonic/gin"

	"tesserak/backend/internal/auth"
)

const (
	testTenantSecret   = "tenant-secret-123"
	testPlatformSecret = "platform-secret-456"
)

func setupBackofficeTestRouter() *gin.Engine {
	gin.SetMode(gin.TestMode)
	r := gin.New()
	api := r.Group("/api/v1")
	NewHandler(NewService(nil, testPlatformSecret)).RegisterRoutes(api)
	return r
}

func TestBackofficeRechazaTokenDeEmpresaCliente(t *testing.T) {
	r := setupBackofficeTestRouter()
	now := time.Now().UTC()

	// Un JWT de empresa (firmado con JWT_SECRET) JAMÁS debe funcionar en /api/v1/backoffice/*
	tenantTok, err := auth.SignHS256(auth.Claims{
		Sub:             1,
		EmpresaID:       1,
		SucursalID:      1,
		Roles:           []string{auth.RolAdministrador},
		EsAdministrador: true,
		Email:           "admin@empresa.com",
		Iat:             now.Unix(),
		Exp:             now.Add(time.Hour).Unix(),
	}, testTenantSecret)
	if err != nil {
		t.Fatalf("error firmando token tenant: %v", err)
	}

	req := httptest.NewRequest(http.MethodGet, "/api/v1/backoffice/empresas", nil)
	req.Header.Set("Authorization", "Bearer "+tenantTok)
	w := httptest.NewRecorder()
	r.ServeHTTP(w, req)

	if w.Code != http.StatusUnauthorized {
		t.Fatalf("esperaba 401 al usar token de empresa en backoffice, obtuve %d (%s)", w.Code, w.Body.String())
	}
}

func TestBackofficeValidaPermisosDeRolPlataforma(t *testing.T) {
	r := setupBackofficeTestRouter()
	now := time.Now().UTC()

	// Operador SOPORTE solo tiene empresas:ver y auditoria:ver; NO puede crear empresas ni administrar planes
	soporteTok, err := SignPlatformJWT(PlatformClaims{
		Sub:           2,
		UUID:          "uuid-soporte",
		Scope:         ScopePlatform,
		Rol:           "SOPORTE",
		Permisos:      []string{"empresas:ver", "auditoria:ver"},
		NombreUsuario: "soporte1",
		Email:         "soporte@tesserak.com",
		Iat:           now.Unix(),
		Exp:           now.Add(time.Hour).Unix(),
	}, testPlatformSecret)
	if err != nil {
		t.Fatalf("error firmando token soporte: %v", err)
	}

	req := httptest.NewRequest(http.MethodPost, "/api/v1/backoffice/empresas", bytes.NewBufferString(`{}`))
	req.Header.Set("Authorization", "Bearer "+soporteTok)
	req.Header.Set("Content-Type", "application/json")
	w := httptest.NewRecorder()
	r.ServeHTTP(w, req)

	if w.Code != http.StatusForbidden {
		t.Fatalf("esperaba 403 para SOPORTE creando empresa, obtuve %d (%s)", w.Code, w.Body.String())
	}
}

func TestBackofficeSuperAdminPasaMiddlewareYValidaPayload(t *testing.T) {
	r := setupBackofficeTestRouter()
	now := time.Now().UTC()

	superTok, err := SignPlatformJWT(PlatformClaims{
		Sub:           1,
		UUID:          "uuid-super",
		Scope:         ScopePlatform,
		Rol:           RolSuperAdmin,
		Permisos:      []string{},
		NombreUsuario: "ivanpalencia",
		Email:         "ivapabe3001@gmail.com",
		Iat:           now.Unix(),
		Exp:           now.Add(time.Hour).Unix(),
	}, testPlatformSecret)
	if err != nil {
		t.Fatalf("error firmando token super_admin: %v", err)
	}

	req := httptest.NewRequest(http.MethodPost, "/api/v1/backoffice/empresas", bytes.NewBufferString(`{"nombre_legal":"A"}`))
	req.Header.Set("Authorization", "Bearer "+superTok)
	req.Header.Set("Content-Type", "application/json")
	w := httptest.NewRecorder()
	r.ServeHTTP(w, req)

	if w.Code != http.StatusBadRequest {
		t.Fatalf("esperaba 400 de validación para SUPER_ADMIN, obtuve %d (%s)", w.Code, w.Body.String())
	}
}
