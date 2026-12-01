package crm

import (
	"context"
	"fmt"
	"net/http"
	"strings"
	"time"

	"github.com/gin-gonic/gin"

	"tesserak/backend/internal/auth"
	"tesserak/backend/internal/httpx"
	"tesserak/backend/internal/ventas"
)

var (
	ErrOportunidadYaConvertidaAVenta = httpx.NewError(http.StatusConflict, "oportunidad_ya_convertida_venta", "esta oportunidad ya fue convertida en una venta")
	ErrOportunidadSinItemsParaVenta  = httpx.NewError(http.StatusUnprocessableEntity, "oportunidad_sin_items", "agrega al menos un producto/servicio o selecciona una cotización antes de generar la venta")
	ErrVentasServiceNoConfigurado    = httpx.NewError(http.StatusInternalServerError, "ventas_no_configurado", "el servicio de ventas no está disponible para conversión")
	ErrSucursalRequeridaParaVenta    = httpx.NewError(http.StatusBadRequest, "sucursal_requerida", "indica la sucursal para registrar la venta")
)

// VentaCreator abstrae la creación de ventas para desacoplar crm de ventas.
type VentaCreator interface {
	Crear(ctx context.Context, empresaID, sucursalDefaultID int32, usuarioID int64, req ventas.CrearVentaRequest) (*ventas.VentaResponse, error)
}

type ConvertirOportunidadAVentaRequest struct {
	CotizacionID     *int64  `json:"cotizacion_id"     binding:"omitnil,gt=0"`
	SucursalID       *int32  `json:"sucursal_id"       binding:"omitnil,gt=0"`
	UbicacionID      *int32  `json:"ubicacion_id"      binding:"omitnil,gt=0"`
	ClienteID        *int64  `json:"cliente_id"        binding:"omitnil,gt=0"`
	Estado           *string `json:"estado"            binding:"omitnil,oneof=BORRADOR REGISTRADA PAGADA"`
	FechaVenta       *string `json:"fecha_venta"`
	FechaVencimiento *string `json:"fecha_vencimiento"`
	Observaciones    *string `json:"observaciones"     binding:"omitnil,max=5000"`
	PuntosRedimir    *int64  `json:"puntos_redimir"    binding:"omitnil,gte=0"`
}

type ConvertirOportunidadAVentaResponse struct {
	Oportunidad OportunidadResponse  `json:"oportunidad"`
	Venta       ventas.VentaResponse `json:"venta"`
}

func (s *Service) WithVentaCreator(vc VentaCreator) *Service {
	s.ventaCreator = vc
	return s
}

func (s *Service) ConvertirOportunidadAVenta(
	ctx context.Context,
	oportunidadID int64,
	actorUserID int64,
	actorSucursalID int32,
	req ConvertirOportunidadAVentaRequest,
) (*ConvertirOportunidadAVentaResponse, error) {
	if s.ventaCreator == nil {
		return nil, ErrVentasServiceNoConfigurado
	}

	o, err := s.repo.FindOportunidadByID(ctx, oportunidadID)
	if err != nil {
		return nil, mapOportunidadError(err)
	}
	if o.VentaID != nil {
		return nil, ErrOportunidadYaConvertidaAVenta
	}

	// Resolver sucursal
	var sucursalID int32
	switch {
	case req.SucursalID != nil && *req.SucursalID > 0:
		sucursalID = *req.SucursalID
	case o.SucursalID != nil && *o.SucursalID > 0:
		sucursalID = *o.SucursalID
	case actorSucursalID > 0:
		sucursalID = actorSucursalID
	default:
		// Buscar la primera sucursal activa de la empresa
		_ = s.repo.db.WithContext(ctx).
			Table("sucursales").
			Select("id").
			Where("empresa_id = ? AND deleted_at IS NULL AND activo = TRUE", o.EmpresaID).
			Order("id ASC").
			Limit(1).
			Scan(&sucursalID).Error
	}
	if sucursalID <= 0 {
		return nil, ErrSucursalRequeridaParaVenta
	}

	// Resolver detalles desde cotización (si se indicó) o desde los ítems de la oportunidad
	detallesVenta := make([]ventas.VentaDetalleInput, 0)
	var cotSeleccionada *Cotizacion

	if req.CotizacionID != nil {
		var cot Cotizacion
		if err := s.repo.db.WithContext(ctx).Preload("Detalles").First(&cot, *req.CotizacionID).Error; err != nil {
			return nil, ErrCotizacionNoEncontrada
		}
		if cot.OportunidadID != o.ID || cot.EmpresaID != o.EmpresaID {
			return nil, ErrCotizacionNoEncontrada
		}
		if cot.VentaID != nil {
			return nil, ErrCotizacionYaConvertida
		}
		cotSeleccionada = &cot
		for _, d := range cot.Detalles {
			// Aplicar descuento porcentual al precio unitario efectivo de la venta
			precioEfectivo := round2(d.PrecioUnitario * (1.0 - d.DescuentoPct/100.0))
			impMonto := d.Impuesto
			detallesVenta = append(detallesVenta, ventas.VentaDetalleInput{
				ArticuloID:     d.ArticuloID,
				Descripcion:    d.Descripcion,
				Cantidad:       d.Cantidad,
				PrecioUnitario: &precioEfectivo,
				Impuesto:       &impMonto,
			})
		}
	} else {
		items, err := s.repo.ListOportunidadItems(ctx, o.ID)
		if err != nil {
			return nil, err
		}
		for _, it := range items {
			precioEfectivo := round2(it.PrecioUnitario * (1.0 - it.DescuentoPct/100.0))
			impMonto := it.Impuesto
			detallesVenta = append(detallesVenta, ventas.VentaDetalleInput{
				ArticuloID:     it.ArticuloID,
				Descripcion:    it.Descripcion,
				Cantidad:       it.Cantidad,
				PrecioUnitario: &precioEfectivo,
				Impuesto:       &impMonto,
			})
		}
	}

	if len(detallesVenta) == 0 {
		return nil, ErrOportunidadSinItemsParaVenta
	}

	// Resolver cliente (tercero_id)
	clienteID := req.ClienteID
	if clienteID == nil && cotSeleccionada != nil && cotSeleccionada.TerceroID != nil {
		clienteID = cotSeleccionada.TerceroID
	}
	if clienteID == nil {
		clienteID = o.TerceroID
	}

	fechaVenta := time.Now().UTC().Format(dateLayout)
	if req.FechaVenta != nil && strings.TrimSpace(*req.FechaVenta) != "" {
		fechaVenta = strings.TrimSpace(*req.FechaVenta)
	}

	obs := fmt.Sprintf("Generada desde CRM Oportunidad #%d (%s)", o.ID, o.Titulo)
	if cotSeleccionada != nil {
		obs = fmt.Sprintf("Generada desde CRM Cotización %s v%d / Oportunidad #%d (%s)", cotSeleccionada.Consecutivo, cotSeleccionada.Version, o.ID, o.Titulo)
	}
	if req.Observaciones != nil && strings.TrimSpace(*req.Observaciones) != "" {
		obs = obs + " — " + strings.TrimSpace(*req.Observaciones)
	}

	usuarioID := actorUserID
	if usuarioID <= 0 {
		usuarioID = o.CreatedBy
	}

	ventaReq := ventas.CrearVentaRequest{
		SucursalID:       &sucursalID,
		UbicacionID:      req.UbicacionID,
		ClienteID:        clienteID,
		MonedaID:         o.MonedaID,
		Estado:           req.Estado,
		FechaVenta:       fechaVenta,
		FechaVencimiento: req.FechaVencimiento,
		Observaciones:    &obs,
		PuntosRedimir:    req.PuntosRedimir,
		Detalles:         detallesVenta,
	}

	ventaResp, err := s.ventaCreator.Crear(ctx, o.EmpresaID, sucursalID, usuarioID, ventaReq)
	if err != nil {
		return nil, err
	}

	// Vincular venta_id en oportunidad (y cotización si aplica) + marcar como ganada si existe etapa ganada
	now := time.Now().UTC()
	cambiosOp := map[string]any{
		"venta_id":          ventaResp.ID,
		"fecha_cierre_real": now,
	}
	if o.TerceroID == nil && ventaResp.ClienteID > 0 {
		cambiosOp["tercero_id"] = ventaResp.ClienteID
	}

	// Buscar una etapa marcada como es_ganada para la empresa
	var etapaGanadaID int32
	_ = s.repo.db.WithContext(ctx).
		Table("crm_estado_oportunidades").
		Select("id").
		Where("empresa_id = ? AND es_ganada = TRUE AND activo = TRUE AND deleted_at IS NULL", o.EmpresaID).
		Order("orden DESC").
		Limit(1).
		Scan(&etapaGanadaID).Error
	if etapaGanadaID > 0 {
		cambiosOp["estado_oportunidad_id"] = etapaGanadaID
		cambiosOp["probabilidad_pct"] = int32(100)
	}

	if err := s.repo.UpdateOportunidad(ctx, o, cambiosOp); err != nil {
		return nil, err
	}
	if cotSeleccionada != nil {
		_ = s.repo.db.WithContext(ctx).
			Model(&Cotizacion{}).
			Where("id = ?", cotSeleccionada.ID).
			Updates(map[string]any{
				"venta_id": ventaResp.ID,
				"estado":   CotEstadoAprobada,
			}).Error
	}

	opUpdated, err := s.ObtenerOportunidad(ctx, o.ID)
	if err != nil {
		return nil, err
	}

	return &ConvertirOportunidadAVentaResponse{
		Oportunidad: *opUpdated,
		Venta:       *ventaResp,
	}, nil
}

func (h *Handler) registerConversionVentaRoutes(g *gin.RouterGroup) {
	g.POST("/oportunidades/:id/convertir-venta", h.convertirOportunidadAVenta)
}

func (h *Handler) convertirOportunidadAVenta(c *gin.Context) {
	id, err := parseID64(c, "id")
	if err != nil {
		httpx.RespondError(c, err)
		return
	}
	var req ConvertirOportunidadAVentaRequest
	if err := c.ShouldBindJSON(&req); err != nil {
		httpx.RespondError(c, httpx.BindError(err))
		return
	}
	var actorID int64
	var actorSucursalID int32
	if claims, ok := auth.ClaimsFromContext(c); ok {
		actorID = claims.Sub
		actorSucursalID = claims.SucursalID
	}
	resp, err := h.svc.ConvertirOportunidadAVenta(c.Request.Context(), id, actorID, actorSucursalID, req)
	if err != nil {
		httpx.RespondError(c, err)
		return
	}
	c.JSON(http.StatusCreated, resp)
}
