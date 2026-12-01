package backoffice

import (
	"net/http"
	"strconv"
	"strings"

	"github.com/gin-gonic/gin"

	"tesserak/backend/internal/httpx"
	"tesserak/backend/internal/lealtad"
)

type Handler struct {
	svc *Service
}

func NewHandler(svc *Service) *Handler {
	return &Handler{svc: svc}
}

// RegisterRoutes registra el Control Plane bajo /api/v1/backoffice con autenticación
// completamente separada (BACKOFFICE_JWT_SECRET + scope="platform").
func (h *Handler) RegisterRoutes(rg *gin.RouterGroup) {
	bo := rg.Group("/backoffice")

	// Login independiente de operadores de plataforma
	bo.POST("/auth/login", h.login)

	// Rutas protegidas con JWT de Control Plane
	priv := bo.Group("")
	priv.Use(RequirePlatformAuth(h.svc.jwtSecret))

	priv.GET("/auth/me", h.me)
	priv.GET("/resumen", h.resumen)
	priv.GET("/monedas", h.listarMonedas)
	priv.GET("/modulos", h.listarModulos)

	// Empresas y onboarding
	priv.GET("/empresas", RequirePermiso("empresas:ver"), h.listarEmpresas)
	priv.POST("/empresas", RequirePermiso("empresas:crear"), h.crearEmpresa)
	priv.PATCH("/empresas/:id", RequirePermiso("empresas:editar"), h.actualizarEmpresa)

	// Módulos por empresa (modulo_empresa)
	priv.GET("/empresas/:id/modulos", RequirePermiso("empresas:ver"), h.listarModulosEmpresa)
	priv.PUT("/empresas/:id/modulos", RequirePermiso("modulos:administrar"), h.actualizarModulosEmpresa)

	// Planes del sistema (Lealtad global / todos los planes)
	priv.GET("/planes", RequirePermiso("planes:administrar"), h.listarPlanes)
	priv.POST("/planes", RequirePermiso("planes:administrar"), h.crearPlan)
	priv.PATCH("/planes/:id", RequirePermiso("planes:administrar"), h.actualizarPlan)
	priv.DELETE("/planes/:id", RequirePermiso("planes:administrar"), h.eliminarPlan)
	priv.GET("/planes/:id/reglas", RequirePermiso("planes:administrar"), h.listarReglasPlan)
	priv.POST("/planes/:id/reglas", RequirePermiso("planes:administrar"), h.crearReglaPlan)
	priv.DELETE("/planes/:id/reglas/:reglaId", RequirePermiso("planes:administrar"), h.eliminarReglaPlan)
	priv.GET("/planes/:id/conciliacion", RequirePermiso("planes:administrar"), h.obtenerConciliacionPlan)

	// Operadores y roles de plataforma
	priv.GET("/roles", RequirePermiso("usuarios_plataforma:administrar"), h.listarRoles)
	priv.GET("/operadores", RequirePermiso("usuarios_plataforma:administrar"), h.listarOperadores)
	priv.POST("/operadores", RequirePermiso("usuarios_plataforma:administrar"), h.crearOperador)
	priv.PATCH("/operadores/:id", RequirePermiso("usuarios_plataforma:administrar"), h.actualizarOperador)
	priv.DELETE("/operadores/:id", RequirePermiso("usuarios_plataforma:administrar"), h.eliminarOperador)

	// Auditoría inmutable
	priv.GET("/auditoria", RequirePermiso("auditoria:ver"), h.listarAuditoria)
}

func (h *Handler) login(c *gin.Context) {
	var req LoginRequest
	if err := c.ShouldBindJSON(&req); err != nil {
		httpx.RespondError(c, httpx.BindError(err))
		return
	}
	resp, err := h.svc.Login(c.Request.Context(), req, c.ClientIP())
	if err != nil {
		httpx.RespondError(c, err)
		return
	}
	c.JSON(http.StatusOK, resp)
}

func (h *Handler) me(c *gin.Context) {
	claims, _ := PlatformClaimsFromContext(c)
	resp, err := h.svc.Me(c.Request.Context(), claims)
	if err != nil {
		httpx.RespondError(c, err)
		return
	}
	c.JSON(http.StatusOK, resp)
}

func (h *Handler) resumen(c *gin.Context) {
	resp, err := h.svc.ObtenerResumen(c.Request.Context())
	if err != nil {
		httpx.RespondError(c, err)
		return
	}
	c.JSON(http.StatusOK, resp)
}

func (h *Handler) listarMonedas(c *gin.Context) {
	resp, err := h.svc.ListarMonedas(c.Request.Context())
	if err != nil {
		httpx.RespondError(c, err)
		return
	}
	c.JSON(http.StatusOK, gin.H{"data": resp})
}

func (h *Handler) listarModulos(c *gin.Context) {
	resp, err := h.svc.ListarCatalogoModulos(c.Request.Context())
	if err != nil {
		httpx.RespondError(c, err)
		return
	}
	c.JSON(http.StatusOK, gin.H{"data": resp})
}

func (h *Handler) listarEmpresas(c *gin.Context) {
	resp, err := h.svc.ListarEmpresas(c.Request.Context(), c.Query("q"))
	if err != nil {
		httpx.RespondError(c, err)
		return
	}
	c.JSON(http.StatusOK, gin.H{"data": resp})
}

func (h *Handler) crearEmpresa(c *gin.Context) {
	claims, _ := PlatformClaimsFromContext(c)
	var req CrearEmpresaOnboardingRequest
	if err := c.ShouldBindJSON(&req); err != nil {
		httpx.RespondError(c, httpx.BindError(err))
		return
	}
	resp, err := h.svc.CrearEmpresaOnboarding(c.Request.Context(), claims, req, c.ClientIP())
	if err != nil {
		httpx.RespondError(c, err)
		return
	}
	c.JSON(http.StatusCreated, resp)
}

func (h *Handler) actualizarEmpresa(c *gin.Context) {
	claims, _ := PlatformClaimsFromContext(c)
	id, err := parseID32Param(c, "id")
	if err != nil {
		httpx.RespondError(c, err)
		return
	}
	var req ActualizarEmpresaBackofficeRequest
	if err := c.ShouldBindJSON(&req); err != nil {
		httpx.RespondError(c, httpx.BindError(err))
		return
	}
	resp, err := h.svc.ActualizarEmpresa(c.Request.Context(), claims, id, req, c.ClientIP())
	if err != nil {
		httpx.RespondError(c, err)
		return
	}
	c.JSON(http.StatusOK, resp)
}

func (h *Handler) listarModulosEmpresa(c *gin.Context) {
	id, err := parseID32Param(c, "id")
	if err != nil {
		httpx.RespondError(c, err)
		return
	}
	resp, err := h.svc.ListarModulosEmpresa(c.Request.Context(), id)
	if err != nil {
		httpx.RespondError(c, err)
		return
	}
	c.JSON(http.StatusOK, gin.H{"data": resp})
}

func (h *Handler) actualizarModulosEmpresa(c *gin.Context) {
	claims, _ := PlatformClaimsFromContext(c)
	id, err := parseID32Param(c, "id")
	if err != nil {
		httpx.RespondError(c, err)
		return
	}
	var req ActualizarModulosEmpresaRequest
	if err := c.ShouldBindJSON(&req); err != nil {
		httpx.RespondError(c, httpx.BindError(err))
		return
	}
	resp, err := h.svc.ActualizarModulosEmpresa(c.Request.Context(), claims, id, req, c.ClientIP())
	if err != nil {
		httpx.RespondError(c, err)
		return
	}
	c.JSON(http.StatusOK, gin.H{"data": resp})
}

func (h *Handler) listarPlanes(c *gin.Context) {
	resp, err := h.svc.ListarPlanesSistema(c.Request.Context(), c.Query("q"), c.Query("alcance"), c.Query("estado"))
	if err != nil {
		httpx.RespondError(c, err)
		return
	}
	c.JSON(http.StatusOK, gin.H{"data": resp})
}

func (h *Handler) crearPlan(c *gin.Context) {
	claims, _ := PlatformClaimsFromContext(c)
	var req lealtad.CrearProgramaRequest
	if err := c.ShouldBindJSON(&req); err != nil {
		httpx.RespondError(c, httpx.BindError(err))
		return
	}
	resp, err := h.svc.CrearPlanGlobal(c.Request.Context(), claims, req, c.ClientIP())
	if err != nil {
		httpx.RespondError(c, err)
		return
	}
	c.JSON(http.StatusCreated, resp)
}

func (h *Handler) actualizarPlan(c *gin.Context) {
	claims, _ := PlatformClaimsFromContext(c)
	id, err := parseID32Param(c, "id")
	if err != nil {
		httpx.RespondError(c, err)
		return
	}
	var req lealtad.ActualizarProgramaRequest
	if err := c.ShouldBindJSON(&req); err != nil {
		httpx.RespondError(c, httpx.BindError(err))
		return
	}
	resp, err := h.svc.ActualizarPlanSistema(c.Request.Context(), claims, id, req, c.ClientIP())
	if err != nil {
		httpx.RespondError(c, err)
		return
	}
	c.JSON(http.StatusOK, resp)
}

func (h *Handler) eliminarPlan(c *gin.Context) {
	claims, _ := PlatformClaimsFromContext(c)
	id, err := parseID32Param(c, "id")
	if err != nil {
		httpx.RespondError(c, err)
		return
	}
	if err := h.svc.EliminarPlanSistema(c.Request.Context(), claims, id, c.ClientIP()); err != nil {
		httpx.RespondError(c, err)
		return
	}
	c.Status(http.StatusNoContent)
}

func (h *Handler) listarReglasPlan(c *gin.Context) {
	id, err := parseID32Param(c, "id")
	if err != nil {
		httpx.RespondError(c, err)
		return
	}
	resp, err := h.svc.ListarReglasPlan(c.Request.Context(), id)
	if err != nil {
		httpx.RespondError(c, err)
		return
	}
	c.JSON(http.StatusOK, gin.H{"data": resp})
}

func (h *Handler) crearReglaPlan(c *gin.Context) {
	claims, _ := PlatformClaimsFromContext(c)
	id, err := parseID32Param(c, "id")
	if err != nil {
		httpx.RespondError(c, err)
		return
	}
	var req lealtad.CrearReglaRequest
	if err := c.ShouldBindJSON(&req); err != nil {
		httpx.RespondError(c, httpx.BindError(err))
		return
	}
	resp, err := h.svc.CrearReglaGlobalPlan(c.Request.Context(), claims, id, req, c.ClientIP())
	if err != nil {
		httpx.RespondError(c, err)
		return
	}
	c.JSON(http.StatusCreated, resp)
}

func (h *Handler) eliminarReglaPlan(c *gin.Context) {
	claims, _ := PlatformClaimsFromContext(c)
	id, err := parseID32Param(c, "id")
	if err != nil {
		httpx.RespondError(c, err)
		return
	}
	reglaID, err := parseID32Param(c, "reglaId")
	if err != nil {
		httpx.RespondError(c, err)
		return
	}
	if err := h.svc.EliminarReglaPlan(c.Request.Context(), claims, id, reglaID, c.ClientIP()); err != nil {
		httpx.RespondError(c, err)
		return
	}
	c.Status(http.StatusNoContent)
}

func (h *Handler) obtenerConciliacionPlan(c *gin.Context) {
	id, err := parseID32Param(c, "id")
	if err != nil {
		httpx.RespondError(c, err)
		return
	}
	resp, err := h.svc.ObtenerConciliacionPlan(c.Request.Context(), id, c.Query("fecha_desde"), c.Query("fecha_hasta"))
	if err != nil {
		httpx.RespondError(c, err)
		return
	}
	c.JSON(http.StatusOK, resp)
}

func (h *Handler) listarRoles(c *gin.Context) {
	resp, err := h.svc.ListarRolesPlataforma(c.Request.Context())
	if err != nil {
		httpx.RespondError(c, err)
		return
	}
	c.JSON(http.StatusOK, gin.H{"data": resp})
}

func (h *Handler) listarOperadores(c *gin.Context) {
	resp, err := h.svc.ListarOperadores(c.Request.Context())
	if err != nil {
		httpx.RespondError(c, err)
		return
	}
	c.JSON(http.StatusOK, gin.H{"data": resp})
}

func (h *Handler) crearOperador(c *gin.Context) {
	claims, _ := PlatformClaimsFromContext(c)
	var req CrearOperadorRequest
	if err := c.ShouldBindJSON(&req); err != nil {
		httpx.RespondError(c, httpx.BindError(err))
		return
	}
	resp, err := h.svc.CrearOperador(c.Request.Context(), claims, req, c.ClientIP())
	if err != nil {
		httpx.RespondError(c, err)
		return
	}
	c.JSON(http.StatusCreated, resp)
}

func (h *Handler) actualizarOperador(c *gin.Context) {
	claims, _ := PlatformClaimsFromContext(c)
	id, err := parseID64Param(c, "id")
	if err != nil {
		httpx.RespondError(c, err)
		return
	}
	var req ActualizarOperadorRequest
	if err := c.ShouldBindJSON(&req); err != nil {
		httpx.RespondError(c, httpx.BindError(err))
		return
	}
	resp, err := h.svc.ActualizarOperador(c.Request.Context(), claims, id, req, c.ClientIP())
	if err != nil {
		httpx.RespondError(c, err)
		return
	}
	c.JSON(http.StatusOK, resp)
}

func (h *Handler) eliminarOperador(c *gin.Context) {
	claims, _ := PlatformClaimsFromContext(c)
	id, err := parseID64Param(c, "id")
	if err != nil {
		httpx.RespondError(c, err)
		return
	}
	if err := h.svc.EliminarOperador(c.Request.Context(), claims, id, c.ClientIP()); err != nil {
		httpx.RespondError(c, err)
		return
	}
	c.Status(http.StatusNoContent)
}

func (h *Handler) listarAuditoria(c *gin.Context) {
	var empID int32
	if raw := strings.TrimSpace(c.Query("empresa_id")); raw != "" {
		if v, err := strconv.ParseInt(raw, 10, 32); err == nil && v > 0 {
			empID = int32(v)
		}
	}
	resp, err := h.svc.ListarAuditoria(c.Request.Context(), c.Query("accion"), empID)
	if err != nil {
		httpx.RespondError(c, err)
		return
	}
	c.JSON(http.StatusOK, gin.H{"data": resp})
}

func parseID32Param(c *gin.Context, param string) (int32, error) {
	v, err := strconv.ParseInt(c.Param(param), 10, 32)
	if err != nil || v <= 0 {
		return 0, httpx.NewError(http.StatusBadRequest, "id_invalido", "el identificador debe ser un entero positivo")
	}
	return int32(v), nil
}

func parseID64Param(c *gin.Context, param string) (int64, error) {
	v, err := strconv.ParseInt(c.Param(param), 10, 64)
	if err != nil || v <= 0 {
		return 0, httpx.NewError(http.StatusBadRequest, "id_invalido", "el identificador debe ser un entero positivo")
	}
	return v, nil
}
