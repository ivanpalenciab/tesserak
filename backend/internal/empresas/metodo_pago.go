package empresas

import (
	"context"
	"errors"
	"net/http"
	"strconv"
	"strings"
	"time"

	"github.com/gin-gonic/gin"
	"github.com/jackc/pgx/v5/pgconn"
	"gorm.io/gorm"

	"tesserak/backend/internal/auth"
	"tesserak/backend/internal/httpx"
)

const NombreMetodoPagoEfectivo = "Efectivo"

var (
	errMetodoPagoNotFound = errors.New("método de pago no encontrado")

	ErrMetodoPagoNoEncontrado    = httpx.NewError(http.StatusNotFound, "metodo_pago_no_encontrado", "el método de pago no existe en la empresa")
	ErrMetodoPagoDuplicado       = httpx.NewError(http.StatusConflict, "metodo_pago_duplicado", "ya existe un método de pago activo con ese nombre en la empresa")
	ErrMetodoPagoDefectoProtegid = httpx.NewError(http.StatusConflict, "metodo_pago_defecto", "no se puede eliminar el método de pago por defecto (Efectivo)")
)

type MetodoPago struct {
	ID          int32          `gorm:"column:id;primaryKey"`
	EmpresaID   int32          `gorm:"column:empresa_id;not null"`
	Nombre      string         `gorm:"column:nombre;not null"`
	Descripcion *string        `gorm:"column:descripcion"`
	EsDefecto   bool           `gorm:"column:es_defecto;not null"`
	Activo      bool           `gorm:"column:activo;not null"`
	CreatedAt   time.Time      `gorm:"column:created_at"`
	UpdatedAt   time.Time      `gorm:"column:updated_at"`
	DeletedAt   gorm.DeletedAt `gorm:"column:deleted_at;index"`
}

func (MetodoPago) TableName() string { return "metodos_pago" }

// =====================================================================
// DTOs
// =====================================================================

type CrearMetodoPagoRequest struct {
	Nombre      string  `json:"nombre"      binding:"required,min=1,max=100"`
	Descripcion *string `json:"descripcion" binding:"omitnil,max=255"`
	Activo      *bool   `json:"activo"`
}

type ActualizarMetodoPagoRequest struct {
	Nombre      *string `json:"nombre"      binding:"omitnil,min=1,max=100"`
	Descripcion *string `json:"descripcion" binding:"omitnil,max=255"`
	Activo      *bool   `json:"activo"`
}

type MetodoPagoResponse struct {
	ID          int32     `json:"id"`
	EmpresaID   int32     `json:"empresa_id"`
	Nombre      string    `json:"nombre"`
	Descripcion *string   `json:"descripcion"`
	EsDefecto   bool      `json:"es_defecto"`
	Activo      bool      `json:"activo"`
	CreatedAt   time.Time `json:"created_at"`
	UpdatedAt   time.Time `json:"updated_at"`
}

func toMetodoPagoResponse(m *MetodoPago) MetodoPagoResponse {
	return MetodoPagoResponse{
		ID:          m.ID,
		EmpresaID:   m.EmpresaID,
		Nombre:      m.Nombre,
		Descripcion: m.Descripcion,
		EsDefecto:   m.EsDefecto,
		Activo:      m.Activo,
		CreatedAt:   m.CreatedAt,
		UpdatedAt:   m.UpdatedAt,
	}
}

// AsegurarMetodoPagoEfectivoTx garantiza que la empresa tenga registrado el método de pago
// por defecto "Efectivo" y retorna su ID. Es idempotente y segura dentro de una transacción.
func AsegurarMetodoPagoEfectivoTx(ctx context.Context, db *gorm.DB, empresaID int32) (int32, error) {
	var existing MetodoPago
	err := db.WithContext(ctx).
		Where("empresa_id = ? AND lower(nombre) = lower(?)", empresaID, NombreMetodoPagoEfectivo).
		First(&existing).Error
	if err == nil {
		return existing.ID, nil
	}
	if !errors.Is(err, gorm.ErrRecordNotFound) {
		return 0, err
	}

	desc := "Pago en dinero en efectivo (método por defecto)"
	mp := &MetodoPago{
		EmpresaID:   empresaID,
		Nombre:      NombreMetodoPagoEfectivo,
		Descripcion: &desc,
		EsDefecto:   true,
		Activo:      true,
	}
	if err := db.WithContext(ctx).Create(mp).Error; err != nil {
		return 0, err
	}
	return mp.ID, nil
}

// =====================================================================
// Repository
// =====================================================================

func (r *Repository) ListMetodosPago(ctx context.Context, empresaID int32, soloActivos *bool) ([]MetodoPago, error) {
	q := r.db.WithContext(ctx).Where("empresa_id = ?", empresaID)
	if soloActivos != nil {
		q = q.Where("activo = ?", *soloActivos)
	}
	var items []MetodoPago
	err := q.Order("es_defecto DESC, nombre ASC, id ASC").Find(&items).Error
	return items, err
}

func (r *Repository) FindMetodoPagoByID(ctx context.Context, empresaID, id int32) (*MetodoPago, error) {
	var m MetodoPago
	err := r.db.WithContext(ctx).Where("id = ? AND empresa_id = ?", id, empresaID).First(&m).Error
	if errors.Is(err, gorm.ErrRecordNotFound) {
		return nil, errMetodoPagoNotFound
	}
	return &m, err
}

func (r *Repository) CreateMetodoPago(ctx context.Context, m *MetodoPago) error {
	return r.db.WithContext(ctx).Create(m).Error
}

func (r *Repository) UpdateMetodoPago(ctx context.Context, m *MetodoPago, cambios map[string]any) error {
	if len(cambios) == 0 {
		return nil
	}
	return r.db.WithContext(ctx).Model(m).Updates(cambios).Error
}

func (r *Repository) SoftDeleteMetodoPago(ctx context.Context, empresaID, id int32) error {
	res := r.db.WithContext(ctx).Where("id = ? AND empresa_id = ?", id, empresaID).Delete(&MetodoPago{})
	if res.Error != nil {
		return res.Error
	}
	if res.RowsAffected == 0 {
		return errMetodoPagoNotFound
	}
	return nil
}

// =====================================================================
// Service
// =====================================================================

func (s *Service) ListarMetodosPago(ctx context.Context, empresaID int32, soloActivos *bool) ([]MetodoPagoResponse, error) {
	items, err := s.repo.ListMetodosPago(ctx, empresaID, soloActivos)
	if err != nil {
		return nil, err
	}
	out := make([]MetodoPagoResponse, 0, len(items))
	for i := range items {
		out = append(out, toMetodoPagoResponse(&items[i]))
	}
	return out, nil
}

func (s *Service) CrearMetodoPago(ctx context.Context, empresaID int32, req CrearMetodoPagoRequest) (*MetodoPagoResponse, error) {
	activo := true
	if req.Activo != nil {
		activo = *req.Activo
	}
	m := &MetodoPago{
		EmpresaID:   empresaID,
		Nombre:      strings.TrimSpace(req.Nombre),
		Descripcion: trimPtr(req.Descripcion),
		EsDefecto:   false,
		Activo:      activo,
	}
	if err := s.repo.CreateMetodoPago(ctx, m); err != nil {
		return nil, mapMetodoPagoError(err)
	}
	resp := toMetodoPagoResponse(m)
	return &resp, nil
}

func (s *Service) ActualizarMetodoPago(ctx context.Context, empresaID, id int32, req ActualizarMetodoPagoRequest) (*MetodoPagoResponse, error) {
	m, err := s.repo.FindMetodoPagoByID(ctx, empresaID, id)
	if err != nil {
		return nil, mapMetodoPagoError(err)
	}

	cambios := map[string]any{}
	if req.Nombre != nil {
		cambios["nombre"] = strings.TrimSpace(*req.Nombre)
	}
	if req.Descripcion != nil {
		cambios["descripcion"] = trimPtr(req.Descripcion)
	}
	if req.Activo != nil {
		cambios["activo"] = *req.Activo
	}

	if err := s.repo.UpdateMetodoPago(ctx, m, cambios); err != nil {
		return nil, mapMetodoPagoError(err)
	}
	actualizado, err := s.repo.FindMetodoPagoByID(ctx, empresaID, id)
	if err != nil {
		return nil, mapMetodoPagoError(err)
	}
	resp := toMetodoPagoResponse(actualizado)
	return &resp, nil
}

func (s *Service) EliminarMetodoPago(ctx context.Context, empresaID, id int32) error {
	m, err := s.repo.FindMetodoPagoByID(ctx, empresaID, id)
	if err != nil {
		return mapMetodoPagoError(err)
	}
	if m.EsDefecto {
		return ErrMetodoPagoDefectoProtegid
	}
	return mapMetodoPagoError(s.repo.SoftDeleteMetodoPago(ctx, empresaID, id))
}

func mapMetodoPagoError(err error) error {
	if err == nil {
		return nil
	}
	if errors.Is(err, errMetodoPagoNotFound) {
		return ErrMetodoPagoNoEncontrado
	}
	var pgErr *pgconn.PgError
	if errors.As(err, &pgErr) && pgErr.Code == "23505" {
		return ErrMetodoPagoDuplicado
	}
	return err
}

// =====================================================================
// Handlers HTTP (/empresas/metodos-pago)
// =====================================================================

func (h *Handler) registerMetodosPagoRoutes(g *gin.RouterGroup) {
	mp := g.Group("/metodos-pago")
	if h.jwtSecret != "" {
		mp.Use(auth.RequireAuth(h.jwtSecret))
		mp.GET("", h.listarMetodosPago)
		mp.POST("", auth.RequireAdmin(), h.crearMetodoPago)
		mp.PATCH("/:id", auth.RequireAdmin(), h.actualizarMetodoPago)
		mp.DELETE("/:id", auth.RequireAdmin(), h.eliminarMetodoPago)
	} else {
		mp.GET("", h.listarMetodosPago)
		mp.POST("", h.crearMetodoPago)
		mp.PATCH("/:id", h.actualizarMetodoPago)
		mp.DELETE("/:id", h.eliminarMetodoPago)
	}
}

func (h *Handler) listarMetodosPago(c *gin.Context) {
	claims, ok := auth.ClaimsFromContext(c)
	if !ok {
		httpx.RespondError(c, auth.ErrNoAutenticado)
		return
	}
	var soloActivos *bool
	if raw := strings.TrimSpace(c.Query("activo")); raw != "" {
		if b, err := strconv.ParseBool(raw); err == nil {
			soloActivos = &b
		}
	}
	items, err := h.svc.ListarMetodosPago(c.Request.Context(), claims.EmpresaID, soloActivos)
	if err != nil {
		httpx.RespondError(c, err)
		return
	}
	c.JSON(http.StatusOK, gin.H{"data": items})
}

func (h *Handler) crearMetodoPago(c *gin.Context) {
	claims, ok := auth.ClaimsFromContext(c)
	if !ok {
		httpx.RespondError(c, auth.ErrNoAutenticado)
		return
	}
	var req CrearMetodoPagoRequest
	if err := c.ShouldBindJSON(&req); err != nil {
		httpx.RespondError(c, httpx.BindError(err))
		return
	}
	resp, err := h.svc.CrearMetodoPago(c.Request.Context(), claims.EmpresaID, req)
	if err != nil {
		httpx.RespondError(c, err)
		return
	}
	c.JSON(http.StatusCreated, resp)
}

func (h *Handler) actualizarMetodoPago(c *gin.Context) {
	claims, ok := auth.ClaimsFromContext(c)
	if !ok {
		httpx.RespondError(c, auth.ErrNoAutenticado)
		return
	}
	id, err := parseID(c)
	if err != nil {
		httpx.RespondError(c, err)
		return
	}
	var req ActualizarMetodoPagoRequest
	if err := c.ShouldBindJSON(&req); err != nil {
		httpx.RespondError(c, httpx.BindError(err))
		return
	}
	resp, err := h.svc.ActualizarMetodoPago(c.Request.Context(), claims.EmpresaID, id, req)
	if err != nil {
		httpx.RespondError(c, err)
		return
	}
	c.JSON(http.StatusOK, resp)
}

func (h *Handler) eliminarMetodoPago(c *gin.Context) {
	claims, ok := auth.ClaimsFromContext(c)
	if !ok {
		httpx.RespondError(c, auth.ErrNoAutenticado)
		return
	}
	id, err := parseID(c)
	if err != nil {
		httpx.RespondError(c, err)
		return
	}
	if err := h.svc.EliminarMetodoPago(c.Request.Context(), claims.EmpresaID, id); err != nil {
		httpx.RespondError(c, err)
		return
	}
	c.Status(http.StatusNoContent)
}
