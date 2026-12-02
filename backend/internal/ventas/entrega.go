package ventas

import (
	"context"
	"errors"
	"net/http"
	"strings"
	"time"

	"github.com/gin-gonic/gin"
	"gorm.io/gorm"

	"tesserak/backend/internal/auth"
	"tesserak/backend/internal/httpx"
)

const (
	EntregaPendiente      = "PENDIENTE"
	EntregaConfirmado     = "CONFIRMADO"
	EntregaEmpacando      = "EMPACANDO"
	EntregaListoParaEnvio = "LISTO_PARA_ENVIO"
	EntregaEnCamino       = "EN_CAMINO"
	EntregaEntregado      = "ENTREGADO"
	EntregaParcial        = "ENTREGA_PARCIAL"
	EntregaDevuelto       = "DEVUELTO"
	EntregaCancelado      = "CANCELADO"

	TipoEntregaRetiroTienda   = "RETIRO_TIENDA"
	TipoEntregaDomicilio      = "DOMICILIO"
	TipoEntregaTransportadora = "TRANSPORTADORA"
)

var (
	errEntregaNotFound = errors.New("entrega no encontrada")

	ErrEntregaNoEncontrada = httpx.NewError(http.StatusNotFound, "entrega_no_encontrada", "el registro de entrega no existe")
)

type Entrega struct {
	ID                   int64          `gorm:"column:id;primaryKey"`
	EmpresaID            int32          `gorm:"column:empresa_id;not null"`
	VentaID              int64          `gorm:"column:venta_id;not null"`
	SucursalID           int32          `gorm:"column:sucursal_id;not null"`
	EstadoEntrega        string         `gorm:"column:estado_entrega;not null"`
	TipoEntrega          string         `gorm:"column:tipo_entrega;not null"`
	DireccionEntrega     *string        `gorm:"column:direccion_entrega"`
	ReceptorNombre       *string        `gorm:"column:receptor_nombre"`
	ReceptorTelefono     *string        `gorm:"column:receptor_telefono"`
	Transportadora       *string        `gorm:"column:transportadora"`
	NumeroGuia           *string        `gorm:"column:numero_guia"`
	FechaEstimadaEntrega *time.Time     `gorm:"column:fecha_estimada_entrega"`
	FechaEntregaReal     *time.Time     `gorm:"column:fecha_entrega_real"`
	UsuarioResponsableID *int64         `gorm:"column:usuario_responsable_id"`
	Observaciones        *string        `gorm:"column:observaciones"`
	CreatedAt            time.Time      `gorm:"column:created_at"`
	UpdatedAt            time.Time      `gorm:"column:updated_at"`
	DeletedAt            gorm.DeletedAt `gorm:"column:deleted_at;index"`

	Venta              *Venta             `gorm:"foreignKey:VentaID;references:ID"`
	Sucursal           *SucursalRef       `gorm:"foreignKey:SucursalID;references:ID"`
	UsuarioResponsable *UsuarioRef        `gorm:"foreignKey:UsuarioResponsableID;references:ID"`
	Historial          []EntregaHistorial `gorm:"foreignKey:EntregaID;references:ID"`
}

func (Entrega) TableName() string { return "ven_entregas" }

type EntregaHistorial struct {
	ID             int64     `gorm:"column:id;primaryKey"`
	EmpresaID      int32     `gorm:"column:empresa_id;not null"`
	EntregaID      int64     `gorm:"column:entrega_id;not null"`
	EstadoAnterior *string   `gorm:"column:estado_anterior"`
	EstadoNuevo    string    `gorm:"column:estado_nuevo;not null"`
	Observaciones  *string   `gorm:"column:observaciones"`
	UsuarioID      int64     `gorm:"column:usuario_id;not null"`
	CreatedAt      time.Time `gorm:"column:created_at"`

	Usuario *UsuarioRef `gorm:"foreignKey:UsuarioID;references:ID"`
}

func (EntregaHistorial) TableName() string { return "ven_entrega_historial" }

// =====================================================================
// DTOs
// =====================================================================

type ListarEntregasQuery struct {
	EstadoEntrega    string  `form:"estado_entrega" binding:"omitempty,oneof=PENDIENTE CONFIRMADO EMPACANDO LISTO_PARA_ENVIO EN_CAMINO ENTREGADO ENTREGA_PARCIAL DEVUELTO CANCELADO"`
	TipoEntrega      string  `form:"tipo_entrega"   binding:"omitempty,oneof=RETIRO_TIENDA DOMICILIO TRANSPORTADORA"`
	VentaID          int64   `form:"venta_id"       binding:"omitempty,gt=0"`
	SucursalID       int32   `form:"sucursal_id"    binding:"omitempty,gt=0"`
	SucursalIDsScope []int32 `form:"-"`
	Q                string  `form:"q"              binding:"omitempty,max=100"`
	Page             int     `form:"page"           binding:"omitempty,gte=1"`
	PageSize         int     `form:"page_size"      binding:"omitempty,gte=1,lte=100"`
}

type CrearEntregaRequest struct {
	VentaID              int64   `json:"venta_id"               binding:"required,gt=0"`
	TipoEntrega          *string `json:"tipo_entrega"           binding:"omitnil,oneof=RETIRO_TIENDA DOMICILIO TRANSPORTADORA"`
	DireccionEntrega     *string `json:"direccion_entrega"      binding:"omitnil,max=255"`
	ReceptorNombre       *string `json:"receptor_nombre"        binding:"omitnil,max=150"`
	ReceptorTelefono     *string `json:"receptor_telefono"      binding:"omitnil,max=50"`
	Transportadora       *string `json:"transportadora"         binding:"omitnil,max=100"`
	NumeroGuia           *string `json:"numero_guia"            binding:"omitnil,max=100"`
	FechaEstimadaEntrega *string `json:"fecha_estimada_entrega"`
	Observaciones        *string `json:"observaciones"          binding:"omitnil,max=5000"`
}

type ActualizarEntregaRequest struct {
	TipoEntrega          *string `json:"tipo_entrega"           binding:"omitnil,oneof=RETIRO_TIENDA DOMICILIO TRANSPORTADORA"`
	DireccionEntrega     *string `json:"direccion_entrega"      binding:"omitnil,max=255"`
	ReceptorNombre       *string `json:"receptor_nombre"        binding:"omitnil,max=150"`
	ReceptorTelefono     *string `json:"receptor_telefono"      binding:"omitnil,max=50"`
	Transportadora       *string `json:"transportadora"         binding:"omitnil,max=100"`
	NumeroGuia           *string `json:"numero_guia"            binding:"omitnil,max=100"`
	FechaEstimadaEntrega *string `json:"fecha_estimada_entrega"`
	Observaciones        *string `json:"observaciones"          binding:"omitnil,max=5000"`
}

type CambiarEstadoEntregaRequest struct {
	EstadoEntrega string  `json:"estado_entrega" binding:"required,oneof=PENDIENTE CONFIRMADO EMPACANDO LISTO_PARA_ENVIO EN_CAMINO ENTREGADO ENTREGA_PARCIAL DEVUELTO CANCELADO"`
	Observaciones *string `json:"observaciones"  binding:"omitnil,max=5000"`
}

type EntregaHistorialResponse struct {
	ID             int64     `json:"id"`
	EstadoAnterior *string   `json:"estado_anterior"`
	EstadoNuevo    string    `json:"estado_nuevo"`
	Observaciones  *string   `json:"observaciones"`
	UsuarioID      int64     `json:"usuario_id"`
	UsuarioNombre  string    `json:"usuario_nombre,omitempty"`
	CreatedAt      time.Time `json:"created_at"`
}

type EntregaResponse struct {
	ID                       int64                      `json:"id"`
	EmpresaID                int32                      `json:"empresa_id"`
	VentaID                  int64                      `json:"venta_id"`
	VentaConsecutivo         string                     `json:"venta_consecutivo,omitempty"`
	VentaFecha               *time.Time                 `json:"venta_fecha,omitempty"`
	VentaTotal               float64                    `json:"venta_total,omitempty"`
	VentaEstado              string                     `json:"venta_estado,omitempty"`
	ClienteID                int64                      `json:"cliente_id,omitempty"`
	ClienteNombre            string                     `json:"cliente_nombre,omitempty"`
	ClienteIdentificacion    string                     `json:"cliente_identificacion,omitempty"`
	SucursalID               int32                      `json:"sucursal_id"`
	SucursalNombre           string                     `json:"sucursal_nombre,omitempty"`
	EstadoEntrega            string                     `json:"estado_entrega"`
	TipoEntrega              string                     `json:"tipo_entrega"`
	DireccionEntrega         *string                    `json:"direccion_entrega"`
	ReceptorNombre           *string                    `json:"receptor_nombre"`
	ReceptorTelefono         *string                    `json:"receptor_telefono"`
	Transportadora           *string                    `json:"transportadora"`
	NumeroGuia               *string                    `json:"numero_guia"`
	FechaEstimadaEntrega     *time.Time                 `json:"fecha_estimada_entrega"`
	FechaEntregaReal         *time.Time                 `json:"fecha_entrega_real"`
	UsuarioResponsableID     *int64                     `json:"usuario_responsable_id"`
	UsuarioResponsableNombre string                     `json:"usuario_responsable_nombre,omitempty"`
	Observaciones            *string                    `json:"observaciones"`
	DetallesVenta            []VentaDetalleResponse     `json:"detalles_venta,omitempty"`
	Historial                []EntregaHistorialResponse `json:"historial,omitempty"`
	CreatedAt                time.Time                  `json:"created_at"`
	UpdatedAt                time.Time                  `json:"updated_at"`
}

type ListaEntregasResponse struct {
	Data           []EntregaResponse `json:"data"`
	Page           int               `json:"page"`
	PageSize       int               `json:"page_size"`
	Total          int64             `json:"total"`
	ResumenEstados map[string]int64  `json:"resumen_estados"`
}

func toEntregaResponse(e *Entrega, includeDetalle bool) EntregaResponse {
	resp := EntregaResponse{
		ID:                   e.ID,
		EmpresaID:            e.EmpresaID,
		VentaID:              e.VentaID,
		SucursalID:           e.SucursalID,
		EstadoEntrega:        e.EstadoEntrega,
		TipoEntrega:          e.TipoEntrega,
		DireccionEntrega:     e.DireccionEntrega,
		ReceptorNombre:       e.ReceptorNombre,
		ReceptorTelefono:     e.ReceptorTelefono,
		Transportadora:       e.Transportadora,
		NumeroGuia:           e.NumeroGuia,
		FechaEstimadaEntrega: e.FechaEstimadaEntrega,
		FechaEntregaReal:     e.FechaEntregaReal,
		UsuarioResponsableID: e.UsuarioResponsableID,
		Observaciones:        e.Observaciones,
		CreatedAt:            e.CreatedAt,
		UpdatedAt:            e.UpdatedAt,
	}
	if e.Sucursal != nil {
		resp.SucursalNombre = e.Sucursal.Nombre
	}
	if e.UsuarioResponsable != nil {
		resp.UsuarioResponsableNombre = strings.TrimSpace(e.UsuarioResponsable.Nombres + " " + e.UsuarioResponsable.Apellidos)
	}
	if e.Venta != nil {
		resp.VentaConsecutivo = e.Venta.Consecutivo
		fv := e.Venta.FechaVenta
		resp.VentaFecha = &fv
		resp.VentaTotal = e.Venta.Total
		resp.VentaEstado = e.Venta.Estado
		resp.ClienteID = e.Venta.ClienteID
		if e.Venta.Cliente != nil {
			resp.ClienteNombre = e.Venta.Cliente.RazonSocial
			resp.ClienteIdentificacion = strings.TrimSpace(e.Venta.Cliente.TipoIdentificacion + " " + e.Venta.Cliente.NumeroIdentificacion)
		}
		if includeDetalle && len(e.Venta.Detalles) > 0 {
			resp.DetallesVenta = make([]VentaDetalleResponse, 0, len(e.Venta.Detalles))
			for _, d := range e.Venta.Detalles {
				item := VentaDetalleResponse{
					ID:             d.ID,
					ArticuloID:     d.ArticuloID,
					Descripcion:    d.Descripcion,
					Cantidad:       d.Cantidad,
					PrecioUnitario: d.PrecioUnitario,
					Subtotal:       d.Subtotal,
					Impuesto:       d.Impuesto,
					Total:          d.Total,
				}
				if d.Articulo != nil {
					item.ArticuloCodigo = d.Articulo.Codigo
					item.ArticuloNombre = d.Articulo.Nombre
				}
				resp.DetallesVenta = append(resp.DetallesVenta, item)
			}
		}
	}
	if includeDetalle {
		resp.Historial = make([]EntregaHistorialResponse, 0, len(e.Historial))
		for _, h := range e.Historial {
			hr := EntregaHistorialResponse{
				ID:             h.ID,
				EstadoAnterior: h.EstadoAnterior,
				EstadoNuevo:    h.EstadoNuevo,
				Observaciones:  h.Observaciones,
				UsuarioID:      h.UsuarioID,
				CreatedAt:      h.CreatedAt,
			}
			if h.Usuario != nil {
				hr.UsuarioNombre = strings.TrimSpace(h.Usuario.Nombres + " " + h.Usuario.Apellidos)
			}
			resp.Historial = append(resp.Historial, hr)
		}
	}
	return resp
}

// =====================================================================
// Hook interno: creación automática al registrar una venta
// =====================================================================

func crearEntregaInicialTx(ctx context.Context, db *gorm.DB, v *Venta, usuarioID int64) error {
	if v.Estado == EstadoAnulada {
		return nil
	}
	obs := "Pedido registrado, pendiente de alistamiento y entrega"
	e := &Entrega{
		EmpresaID:            v.EmpresaID,
		VentaID:              v.ID,
		SucursalID:           v.SucursalID,
		EstadoEntrega:        EntregaPendiente,
		TipoEntrega:          TipoEntregaRetiroTienda,
		UsuarioResponsableID: &usuarioID,
		Observaciones:        &obs,
	}
	if err := db.WithContext(ctx).Create(e).Error; err != nil {
		return err
	}
	histObs := "Entrega creada automáticamente al registrar la venta"
	h := &EntregaHistorial{
		EmpresaID:     v.EmpresaID,
		EntregaID:     e.ID,
		EstadoNuevo:   EntregaPendiente,
		Observaciones: &histObs,
		UsuarioID:     usuarioID,
	}
	return db.WithContext(ctx).Create(h).Error
}

// =====================================================================
// Service: Entregas
// =====================================================================

func (s *Service) ListarEntregas(ctx context.Context, empresaID int32, q ListarEntregasQuery) (*ListaEntregasResponse, error) {
	if q.Page < 1 {
		q.Page = 1
	}
	if q.PageSize < 1 {
		q.PageSize = defaultPageSize
	}
	if q.PageSize > maxPageSize {
		q.PageSize = maxPageSize
	}

	base := s.repo.db.WithContext(ctx).
		Model(&Entrega{}).
		Joins("JOIN ven_ventas v ON v.id = ven_entregas.venta_id AND v.empresa_id = ven_entregas.empresa_id AND v.deleted_at IS NULL").
		Joins("LEFT JOIN tercero_maestro cli ON cli.id = v.cliente_id").
		Where("ven_entregas.empresa_id = ?", empresaID)

	if len(q.SucursalIDsScope) > 0 {
		base = base.Where("ven_entregas.sucursal_id IN ?", q.SucursalIDsScope)
	}
	if q.SucursalID > 0 {
		base = base.Where("ven_entregas.sucursal_id = ?", q.SucursalID)
	}

	// Resumen de conteo por estado (antes de filtrar por estado_entrega)
	type estRow struct {
		Estado string `gorm:"column:estado_entrega"`
		Total  int64  `gorm:"column:total"`
	}
	var estRows []estRow
	_ = base.Session(&gorm.Session{}).
		Select("ven_entregas.estado_entrega, COUNT(*) AS total").
		Group("ven_entregas.estado_entrega").
		Scan(&estRows).Error
	resumen := make(map[string]int64, len(estRows))
	for _, r := range estRows {
		resumen[r.Estado] = r.Total
	}

	filtered := base.Session(&gorm.Session{})
	if q.EstadoEntrega != "" {
		filtered = filtered.Where("ven_entregas.estado_entrega = ?", q.EstadoEntrega)
	}
	if q.TipoEntrega != "" {
		filtered = filtered.Where("ven_entregas.tipo_entrega = ?", q.TipoEntrega)
	}
	if q.VentaID > 0 {
		filtered = filtered.Where("ven_entregas.venta_id = ?", q.VentaID)
	}
	if term := strings.TrimSpace(q.Q); term != "" {
		like := "%" + escapeLike(term) + "%"
		filtered = filtered.Where(
			`v.consecutivo ILIKE ? OR cli.razon_social ILIKE ? OR cli.numero_identificacion ILIKE ?
			 OR ven_entregas.numero_guia ILIKE ? OR ven_entregas.transportadora ILIKE ? OR ven_entregas.receptor_nombre ILIKE ?`,
			like, like, like, like, like, like,
		)
	}

	var total int64
	if err := filtered.Count(&total).Error; err != nil {
		return nil, err
	}

	var items []Entrega
	err := filtered.
		Preload("Sucursal").
		Preload("UsuarioResponsable").
		Preload("Venta").
		Preload("Venta.Cliente").
		Order("ven_entregas.updated_at DESC, ven_entregas.id DESC").
		Offset((q.Page - 1) * q.PageSize).
		Limit(q.PageSize).
		Find(&items).Error
	if err != nil {
		return nil, err
	}

	data := make([]EntregaResponse, 0, len(items))
	for i := range items {
		data = append(data, toEntregaResponse(&items[i], false))
	}
	return &ListaEntregasResponse{
		Data:           data,
		Page:           q.Page,
		PageSize:       q.PageSize,
		Total:          total,
		ResumenEstados: resumen,
	}, nil
}

func (s *Service) ObtenerEntrega(ctx context.Context, empresaID int32, id int64) (*EntregaResponse, error) {
	var e Entrega
	err := s.repo.db.WithContext(ctx).
		Preload("Sucursal").
		Preload("UsuarioResponsable").
		Preload("Venta").
		Preload("Venta.Cliente").
		Preload("Venta.Detalles", func(db *gorm.DB) *gorm.DB {
			return db.Order("id ASC")
		}).
		Preload("Venta.Detalles.Articulo").
		Preload("Historial", func(db *gorm.DB) *gorm.DB {
			return db.Order("created_at DESC, id DESC")
		}).
		Preload("Historial.Usuario").
		Where("empresa_id = ? AND id = ?", empresaID, id).
		First(&e).Error
	if errors.Is(err, gorm.ErrRecordNotFound) {
		return nil, ErrEntregaNoEncontrada
	}
	if err != nil {
		return nil, err
	}
	resp := toEntregaResponse(&e, true)
	return &resp, nil
}

func (s *Service) CrearEntrega(ctx context.Context, empresaID int32, usuarioID int64, req CrearEntregaRequest) (*EntregaResponse, error) {
	fechaEst, err := parseTimestampPtr(req.FechaEstimadaEntrega)
	if err != nil {
		return nil, ErrFechaInvalida
	}
	tipo := TipoEntregaRetiroTienda
	if req.TipoEntrega != nil {
		tipo = *req.TipoEntrega
	}

	var entregaID int64
	err = s.repo.WithTx(ctx, func(tx *Repository) error {
		v, err := tx.FindByID(ctx, empresaID, req.VentaID)
		if err != nil {
			return err
		}
		e := &Entrega{
			EmpresaID:            empresaID,
			VentaID:              v.ID,
			SucursalID:           v.SucursalID,
			EstadoEntrega:        EntregaPendiente,
			TipoEntrega:          tipo,
			DireccionEntrega:     trimPtr(req.DireccionEntrega),
			ReceptorNombre:       trimPtr(req.ReceptorNombre),
			ReceptorTelefono:     trimPtr(req.ReceptorTelefono),
			Transportadora:       trimPtr(req.Transportadora),
			NumeroGuia:           trimPtr(req.NumeroGuia),
			FechaEstimadaEntrega: fechaEst,
			UsuarioResponsableID: &usuarioID,
			Observaciones:        trimPtr(req.Observaciones),
		}
		if err := tx.DB().WithContext(ctx).Create(e).Error; err != nil {
			return err
		}
		obs := "Entrega creada manualmente"
		if req.Observaciones != nil && strings.TrimSpace(*req.Observaciones) != "" {
			obs = strings.TrimSpace(*req.Observaciones)
		}
		h := &EntregaHistorial{
			EmpresaID:     empresaID,
			EntregaID:     e.ID,
			EstadoNuevo:   EntregaPendiente,
			Observaciones: &obs,
			UsuarioID:     usuarioID,
		}
		if err := tx.DB().WithContext(ctx).Create(h).Error; err != nil {
			return err
		}
		entregaID = e.ID
		return nil
	})
	if err != nil {
		return nil, mapError(err)
	}
	return s.ObtenerEntrega(ctx, empresaID, entregaID)
}

func (s *Service) ActualizarEntrega(ctx context.Context, empresaID int32, id int64, usuarioID int64, req ActualizarEntregaRequest) (*EntregaResponse, error) {
	fechaEst, err := parseTimestampPtr(req.FechaEstimadaEntrega)
	if err != nil {
		return nil, ErrFechaInvalida
	}

	cambios := map[string]any{
		"usuario_responsable_id": usuarioID,
	}
	if req.TipoEntrega != nil {
		cambios["tipo_entrega"] = *req.TipoEntrega
	}
	if req.DireccionEntrega != nil {
		cambios["direccion_entrega"] = trimPtr(req.DireccionEntrega)
	}
	if req.ReceptorNombre != nil {
		cambios["receptor_nombre"] = trimPtr(req.ReceptorNombre)
	}
	if req.ReceptorTelefono != nil {
		cambios["receptor_telefono"] = trimPtr(req.ReceptorTelefono)
	}
	if req.Transportadora != nil {
		cambios["transportadora"] = trimPtr(req.Transportadora)
	}
	if req.NumeroGuia != nil {
		cambios["numero_guia"] = trimPtr(req.NumeroGuia)
	}
	if req.FechaEstimadaEntrega != nil {
		cambios["fecha_estimada_entrega"] = fechaEst
	}
	if req.Observaciones != nil {
		cambios["observaciones"] = trimPtr(req.Observaciones)
	}

	res := s.repo.db.WithContext(ctx).
		Model(&Entrega{}).
		Where("empresa_id = ? AND id = ?", empresaID, id).
		Updates(cambios)
	if res.Error != nil {
		return nil, res.Error
	}
	if res.RowsAffected == 0 {
		return nil, ErrEntregaNoEncontrada
	}
	return s.ObtenerEntrega(ctx, empresaID, id)
}

func (s *Service) CambiarEstadoEntrega(ctx context.Context, empresaID int32, id int64, usuarioID int64, req CambiarEstadoEntregaRequest) (*EntregaResponse, error) {
	err := s.repo.WithTx(ctx, func(tx *Repository) error {
		var e Entrega
		err := tx.DB().WithContext(ctx).
			Where("empresa_id = ? AND id = ?", empresaID, id).
			First(&e).Error
		if errors.Is(err, gorm.ErrRecordNotFound) {
			return errEntregaNotFound
		}
		if err != nil {
			return err
		}

		prev := e.EstadoEntrega
		cambios := map[string]any{
			"estado_entrega":         req.EstadoEntrega,
			"usuario_responsable_id": usuarioID,
		}
		if req.EstadoEntrega == EntregaEntregado {
			now := time.Now().UTC()
			cambios["fecha_entrega_real"] = now
		}
		if req.Observaciones != nil && strings.TrimSpace(*req.Observaciones) != "" {
			cambios["observaciones"] = trimPtr(req.Observaciones)
		}

		if err := tx.DB().WithContext(ctx).
			Model(&Entrega{}).
			Where("empresa_id = ? AND id = ?", empresaID, id).
			Updates(cambios).Error; err != nil {
			return err
		}

		h := &EntregaHistorial{
			EmpresaID:      empresaID,
			EntregaID:      e.ID,
			EstadoAnterior: &prev,
			EstadoNuevo:    req.EstadoEntrega,
			Observaciones:  trimPtr(req.Observaciones),
			UsuarioID:      usuarioID,
		}
		return tx.DB().WithContext(ctx).Create(h).Error
	})
	if err != nil {
		if errors.Is(err, errEntregaNotFound) {
			return nil, ErrEntregaNoEncontrada
		}
		return nil, err
	}
	return s.ObtenerEntrega(ctx, empresaID, id)
}

// =====================================================================
// Handlers HTTP (/ventas/entregas)
// =====================================================================

func (h *Handler) registerEntregasRoutes(g *gin.RouterGroup) {
	ent := g.Group("/entregas")
	ent.Use(auth.RequirePermission((*auth.Claims).CanAccessVentas))
	ent.GET("", h.listarEntregas)
	ent.POST("", h.crearEntrega)
	ent.GET("/:id", h.obtenerEntrega)
	ent.PATCH("/:id", h.actualizarEntrega)
	ent.PATCH("/:id/estado", h.cambiarEstadoEntrega)
}

func (h *Handler) listarEntregas(c *gin.Context) {
	claims, ok := requireClaims(c)
	if !ok {
		return
	}
	var q ListarEntregasQuery
	if err := c.ShouldBindQuery(&q); err != nil {
		httpx.RespondError(c, httpx.BindError(err))
		return
	}
	if q.SucursalID > 0 && !claims.HasSucursal(q.SucursalID) {
		httpx.RespondError(c, auth.ErrSucursalNoAutorizada)
		return
	}
	if !claims.EsAdministrador {
		q.SucursalIDsScope = claims.AllowedSucursalIDs()
	}
	resp, err := h.svc.ListarEntregas(c.Request.Context(), claims.EmpresaID, q)
	if err != nil {
		httpx.RespondError(c, err)
		return
	}
	c.JSON(http.StatusOK, resp)
}

func (h *Handler) obtenerEntrega(c *gin.Context) {
	claims, ok := requireClaims(c)
	if !ok {
		return
	}
	id, err := parseID64(c, "id")
	if err != nil {
		httpx.RespondError(c, err)
		return
	}
	resp, err := h.svc.ObtenerEntrega(c.Request.Context(), claims.EmpresaID, id)
	if err != nil {
		httpx.RespondError(c, err)
		return
	}
	if !claims.HasSucursal(resp.SucursalID) {
		httpx.RespondError(c, auth.ErrSucursalNoAutorizada)
		return
	}
	c.JSON(http.StatusOK, resp)
}

func (h *Handler) crearEntrega(c *gin.Context) {
	claims, ok := requireClaims(c)
	if !ok {
		return
	}
	var req CrearEntregaRequest
	if err := c.ShouldBindJSON(&req); err != nil {
		httpx.RespondError(c, httpx.BindError(err))
		return
	}
	resp, err := h.svc.CrearEntrega(c.Request.Context(), claims.EmpresaID, claims.Sub, req)
	if err != nil {
		httpx.RespondError(c, err)
		return
	}
	c.JSON(http.StatusCreated, resp)
}

func (h *Handler) actualizarEntrega(c *gin.Context) {
	claims, ok := requireClaims(c)
	if !ok {
		return
	}
	id, err := parseID64(c, "id")
	if err != nil {
		httpx.RespondError(c, err)
		return
	}
	var req ActualizarEntregaRequest
	if err := c.ShouldBindJSON(&req); err != nil {
		httpx.RespondError(c, httpx.BindError(err))
		return
	}
	resp, err := h.svc.ActualizarEntrega(c.Request.Context(), claims.EmpresaID, id, claims.Sub, req)
	if err != nil {
		httpx.RespondError(c, err)
		return
	}
	c.JSON(http.StatusOK, resp)
}

func (h *Handler) cambiarEstadoEntrega(c *gin.Context) {
	claims, ok := requireClaims(c)
	if !ok {
		return
	}
	id, err := parseID64(c, "id")
	if err != nil {
		httpx.RespondError(c, err)
		return
	}
	var req CambiarEstadoEntregaRequest
	if err := c.ShouldBindJSON(&req); err != nil {
		httpx.RespondError(c, httpx.BindError(err))
		return
	}
	resp, err := h.svc.CambiarEstadoEntrega(c.Request.Context(), claims.EmpresaID, id, claims.Sub, req)
	if err != nil {
		httpx.RespondError(c, err)
		return
	}
	c.JSON(http.StatusOK, resp)
}
