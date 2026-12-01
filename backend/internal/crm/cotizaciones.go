package crm

import (
	"context"
	"errors"
	"net/http"
	"strings"
	"time"

	"github.com/gin-gonic/gin"
	"gorm.io/gorm"

	"tesserak/backend/internal/auth"
	"tesserak/backend/internal/consecutivos"
	"tesserak/backend/internal/httpx"
)

const (
	CotEstadoBorrador  = "BORRADOR"
	CotEstadoEnviada   = "ENVIADA"
	CotEstadoAprobada  = "APROBADA"
	CotEstadoRechazada = "RECHAZADA"
	CotEstadoVencida   = "VENCIDA"
)

var (
	errCotizacionNotFound = errors.New("cotización no encontrada")

	ErrCotizacionNoEncontrada    = httpx.NewError(http.StatusNotFound, "cotizacion_no_encontrada", "la cotización no existe")
	ErrCotizacionSinDetalles     = httpx.NewError(http.StatusUnprocessableEntity, "cotizacion_sin_detalles", "la oportunidad no tiene ítems ni se enviaron detalles para cotizar")
	ErrCotizacionFechaValidez    = httpx.NewError(http.StatusBadRequest, "fecha_validez_invalida", "fecha_validez debe ser mayor o igual a fecha_emision")
	ErrCotizacionYaConvertida    = httpx.NewError(http.StatusConflict, "cotizacion_ya_convertida", "la cotización ya fue convertida en una venta")
)

type Cotizacion struct {
	ID                     int64          `gorm:"column:id;primaryKey"`
	EmpresaID              int32          `gorm:"column:empresa_id;not null"`
	SucursalID             *int32         `gorm:"column:sucursal_id"`
	OportunidadID          int64          `gorm:"column:oportunidad_id;not null"`
	TerceroID              *int64         `gorm:"column:tercero_id"`
	ListaPrecioID          *int32         `gorm:"column:lista_precio_id"`
	MonedaID               *int32         `gorm:"column:moneda_id"`
	Consecutivo            string         `gorm:"column:consecutivo;not null"`
	Version                int32          `gorm:"column:version;not null"`
	Estado                 string         `gorm:"column:estado;not null"`
	FechaEmision           time.Time      `gorm:"column:fecha_emision;type:date;not null"`
	FechaValidez           *time.Time     `gorm:"column:fecha_validez;type:date"`
	Subtotal               float64        `gorm:"column:subtotal;not null"`
	TotalDescuento         float64        `gorm:"column:total_descuento;not null"`
	TotalImpuesto          float64        `gorm:"column:total_impuesto;not null"`
	Total                  float64        `gorm:"column:total;not null"`
	CondicionesComerciales *string        `gorm:"column:condiciones_comerciales"`
	Notas                  *string        `gorm:"column:notas"`
	VentaID                *int64         `gorm:"column:venta_id"`
	CreatedBy              int64          `gorm:"column:created_by;not null"`
	CreatedAt              time.Time      `gorm:"column:created_at"`
	UpdatedAt              time.Time      `gorm:"column:updated_at"`
	DeletedAt              gorm.DeletedAt `gorm:"column:deleted_at;index"`

	Detalles []CotizacionDetalle `gorm:"foreignKey:CotizacionID;references:ID"`
}

func (Cotizacion) TableName() string { return "crm_cotizaciones" }

type CotizacionDetalle struct {
	ID             int64   `gorm:"column:id;primaryKey"`
	CotizacionID   int64   `gorm:"column:cotizacion_id;not null"`
	ArticuloID     int32   `gorm:"column:articulo_id;not null"`
	Descripcion    *string `gorm:"column:descripcion"`
	Cantidad       float64 `gorm:"column:cantidad;not null"`
	PrecioUnitario float64 `gorm:"column:precio_unitario;not null"`
	DescuentoPct   float64 `gorm:"column:descuento_pct;not null"`
	ImpuestoPct    float64 `gorm:"column:impuesto_pct;not null"`
	Subtotal       float64 `gorm:"column:subtotal;not null"`
	Impuesto       float64 `gorm:"column:impuesto;not null"`
	Total          float64 `gorm:"column:total;not null"`
}

func (CotizacionDetalle) TableName() string { return "crm_cotizacion_detalles" }

// =====================================================================
// DTOs
// =====================================================================

type CotizacionDetalleInput struct {
	ArticuloID     int32    `json:"articulo_id"     binding:"required,gt=0"`
	Descripcion    *string  `json:"descripcion"     binding:"omitnil,max=255"`
	Cantidad       float64  `json:"cantidad"        binding:"required,gt=0"`
	PrecioUnitario float64  `json:"precio_unitario" binding:"gte=0"`
	DescuentoPct   *float64 `json:"descuento_pct"   binding:"omitnil,gte=0,lte=100"`
	ImpuestoPct    *float64 `json:"impuesto_pct"    binding:"omitnil,gte=0,lte=100"`
}

type CrearCotizacionRequest struct {
	FechaEmision           *string                  `json:"fecha_emision"`
	FechaValidez           *string                  `json:"fecha_validez"`
	TerceroID              *int64                   `json:"tercero_id"              binding:"omitnil,gt=0"`
	ListaPrecioID          *int32                   `json:"lista_precio_id"         binding:"omitnil,gt=0"`
	MonedaID               *int32                   `json:"moneda_id"               binding:"omitnil,gt=0"`
	CondicionesComerciales *string                  `json:"condiciones_comerciales" binding:"omitnil,max=5000"`
	Notas                  *string                  `json:"notas"                   binding:"omitnil,max=5000"`
	Detalles               []CotizacionDetalleInput `json:"detalles"                binding:"omitempty,dive"`
	CreatedBy              *int64                   `json:"created_by"              binding:"omitnil,gt=0"`
}

type CambiarEstadoCotizacionRequest struct {
	Estado string `json:"estado" binding:"required,oneof=BORRADOR ENVIADA APROBADA RECHAZADA VENCIDA"`
}

type CotizacionDetalleResponse struct {
	ID             int64   `json:"id"`
	ArticuloID     int32   `json:"articulo_id"`
	ArticuloCodigo string  `json:"articulo_codigo,omitempty"`
	ArticuloNombre string  `json:"articulo_nombre,omitempty"`
	Descripcion    *string `json:"descripcion"`
	Cantidad       float64 `json:"cantidad"`
	PrecioUnitario float64 `json:"precio_unitario"`
	DescuentoPct   float64 `json:"descuento_pct"`
	ImpuestoPct    float64 `json:"impuesto_pct"`
	Subtotal       float64 `json:"subtotal"`
	Impuesto       float64 `json:"impuesto"`
	Total          float64 `json:"total"`
}

type CotizacionResponse struct {
	ID                     int64                       `json:"id"`
	EmpresaID              int32                       `json:"empresa_id"`
	SucursalID             *int32                      `json:"sucursal_id"`
	OportunidadID          int64                       `json:"oportunidad_id"`
	TerceroID              *int64                      `json:"tercero_id"`
	TerceroNombre          string                      `json:"tercero_nombre,omitempty"`
	ListaPrecioID          *int32                      `json:"lista_precio_id"`
	MonedaID               *int32                      `json:"moneda_id"`
	Consecutivo            string                      `json:"consecutivo"`
	Version                int32                       `json:"version"`
	Estado                 string                      `json:"estado"`
	FechaEmision           string                      `json:"fecha_emision"`
	FechaValidez           *string                     `json:"fecha_validez"`
	Subtotal               float64                     `json:"subtotal"`
	TotalDescuento         float64                     `json:"total_descuento"`
	TotalImpuesto          float64                     `json:"total_impuesto"`
	Total                  float64                     `json:"total"`
	CondicionesComerciales *string                     `json:"condiciones_comerciales"`
	Notas                  *string                     `json:"notas"`
	VentaID                *int64                      `json:"venta_id"`
	CreatedBy              int64                       `json:"created_by"`
	CreatedAt              time.Time                   `json:"created_at"`
	UpdatedAt              time.Time                   `json:"updated_at"`
	Detalles               []CotizacionDetalleResponse `json:"detalles,omitempty"`
}

// =====================================================================
// Helpers
// =====================================================================

func (s *Service) toCotizacionResponse(ctx context.Context, c *Cotizacion, includeDetalles bool) CotizacionResponse {
	var fechaVal *string
	if c.FechaValidez != nil {
		str := c.FechaValidez.Format(dateLayout)
		fechaVal = &str
	}
	resp := CotizacionResponse{
		ID:                     c.ID,
		EmpresaID:              c.EmpresaID,
		SucursalID:             c.SucursalID,
		OportunidadID:          c.OportunidadID,
		TerceroID:              c.TerceroID,
		ListaPrecioID:          c.ListaPrecioID,
		MonedaID:               c.MonedaID,
		Consecutivo:            c.Consecutivo,
		Version:                c.Version,
		Estado:                 c.Estado,
		FechaEmision:           c.FechaEmision.Format(dateLayout),
		FechaValidez:           fechaVal,
		Subtotal:               c.Subtotal,
		TotalDescuento:         c.TotalDescuento,
		TotalImpuesto:          c.TotalImpuesto,
		Total:                  c.Total,
		CondicionesComerciales: c.CondicionesComerciales,
		Notas:                  c.Notas,
		VentaID:                c.VentaID,
		CreatedBy:              c.CreatedBy,
		CreatedAt:              c.CreatedAt,
		UpdatedAt:              c.UpdatedAt,
	}

	if c.TerceroID != nil {
		var nombre string
		_ = s.repo.db.WithContext(ctx).
			Table("tercero_maestro").
			Select("razon_social").
			Where("id = ? AND deleted_at IS NULL", *c.TerceroID).
			Scan(&nombre).Error
		resp.TerceroNombre = nombre
	}

	if includeDetalles && len(c.Detalles) > 0 {
		artIDs := make([]int32, 0, len(c.Detalles))
		seen := map[int32]struct{}{}
		for _, d := range c.Detalles {
			if _, ok := seen[d.ArticuloID]; !ok {
				seen[d.ArticuloID] = struct{}{}
				artIDs = append(artIDs, d.ArticuloID)
			}
		}
		type artRow struct {
			ID     int32  `gorm:"column:id"`
			Codigo string `gorm:"column:codigo"`
			Nombre string `gorm:"column:nombre"`
		}
		var rows []artRow
		_ = s.repo.db.WithContext(ctx).
			Table("articulos").
			Select("id, codigo, nombre").
			Where("empresa_id = ? AND id IN ?", c.EmpresaID, artIDs).
			Scan(&rows).Error
		artMap := make(map[int32]artRow, len(rows))
		for _, r := range rows {
			artMap[r.ID] = r
		}

		resp.Detalles = make([]CotizacionDetalleResponse, 0, len(c.Detalles))
		for _, d := range c.Detalles {
			a := artMap[d.ArticuloID]
			resp.Detalles = append(resp.Detalles, CotizacionDetalleResponse{
				ID:             d.ID,
				ArticuloID:     d.ArticuloID,
				ArticuloCodigo: a.Codigo,
				ArticuloNombre: a.Nombre,
				Descripcion:    d.Descripcion,
				Cantidad:       d.Cantidad,
				PrecioUnitario: d.PrecioUnitario,
				DescuentoPct:   d.DescuentoPct,
				ImpuestoPct:    d.ImpuestoPct,
				Subtotal:       d.Subtotal,
				Impuesto:       d.Impuesto,
				Total:          d.Total,
			})
		}
	}
	return resp
}

// =====================================================================
// Service: Cotizaciones
// =====================================================================

func (s *Service) CrearCotizacion(ctx context.Context, oportunidadID int64, actorUserID int64, req CrearCotizacionRequest) (*CotizacionResponse, error) {
	fechaEmision := time.Now().UTC()
	if req.FechaEmision != nil && strings.TrimSpace(*req.FechaEmision) != "" {
		f, err := parseDate(*req.FechaEmision)
		if err != nil {
			return nil, ErrFechaInvalida
		}
		fechaEmision = f
	}
	var fechaValidez *time.Time
	if req.FechaValidez != nil && strings.TrimSpace(*req.FechaValidez) != "" {
		f, err := parseDate(*req.FechaValidez)
		if err != nil {
			return nil, ErrFechaInvalida
		}
		if f.Before(fechaEmision.Truncate(24 * time.Hour)) {
			return nil, ErrCotizacionFechaValidez
		}
		fechaValidez = &f
	} else {
		f := fechaEmision.AddDate(0, 0, 15)
		fechaValidez = &f
	}

	var creada *Cotizacion
	err := s.repo.WithTx(ctx, func(tx *Repository) error {
		o, err := tx.FindOportunidadByID(ctx, oportunidadID)
		if err != nil {
			return err
		}

		createdBy := actorUserID
		if createdBy <= 0 && req.CreatedBy != nil {
			createdBy = *req.CreatedBy
		}
		if createdBy <= 0 {
			createdBy = o.CreatedBy
		}

		// Construir líneas desde req.Detalles o desde crm_oportunidad_items
		detalles := make([]CotizacionDetalle, 0)
		var subtotalSum, descSum, impSum, totalSum float64

		if len(req.Detalles) > 0 {
			for _, d := range req.Detalles {
				_, _, tarifaDef, ok, err := tx.articuloInfoEmpresa(ctx, o.EmpresaID, d.ArticuloID)
				if err != nil {
					return err
				}
				if !ok {
					return ErrArticuloInvalido
				}
				var descPct float64
				if d.DescuentoPct != nil {
					descPct = *d.DescuentoPct
				}
				impPct := tarifaDef
				if d.ImpuestoPct != nil {
					impPct = *d.ImpuestoPct
				}
				sub, desc, imp, tot := calcularTotalesLinea(d.Cantidad, d.PrecioUnitario, descPct, impPct)
				subtotalSum = round2(subtotalSum + sub)
				descSum = round2(descSum + desc)
				impSum = round2(impSum + imp)
				totalSum = round2(totalSum + tot)
				detalles = append(detalles, CotizacionDetalle{
					ArticuloID:     d.ArticuloID,
					Descripcion:    trimPtr(d.Descripcion),
					Cantidad:       d.Cantidad,
					PrecioUnitario: d.PrecioUnitario,
					DescuentoPct:   descPct,
					ImpuestoPct:    impPct,
					Subtotal:       sub,
					Impuesto:       imp,
					Total:          tot,
				})
			}
		} else {
			items, err := tx.ListOportunidadItems(ctx, o.ID)
			if err != nil {
				return err
			}
			if len(items) == 0 {
				return ErrCotizacionSinDetalles
			}
			for _, it := range items {
				sub, desc, imp, tot := calcularTotalesLinea(it.Cantidad, it.PrecioUnitario, it.DescuentoPct, it.ImpuestoPct)
				subtotalSum = round2(subtotalSum + sub)
				descSum = round2(descSum + desc)
				impSum = round2(impSum + imp)
				totalSum = round2(totalSum + tot)
				detalles = append(detalles, CotizacionDetalle{
					ArticuloID:     it.ArticuloID,
					Descripcion:    it.Descripcion,
					Cantidad:       it.Cantidad,
					PrecioUnitario: it.PrecioUnitario,
					DescuentoPct:   it.DescuentoPct,
					ImpuestoPct:    it.ImpuestoPct,
					Subtotal:       sub,
					Impuesto:       imp,
					Total:          tot,
				})
			}
		}

		// Siguiente versión para esta oportunidad
		var maxVersion int32
		if err := tx.db.WithContext(ctx).
			Table("crm_cotizaciones").
			Select("COALESCE(MAX(version), 0)").
			Where("oportunidad_id = ? AND deleted_at IS NULL", o.ID).
			Scan(&maxVersion).Error; err != nil {
			return err
		}

		consecutivo, err := consecutivos.GenerarConsecutivoTx(ctx, tx.db, o.EmpresaID, consecutivos.TipoCotizacion, fechaEmision)
		if err != nil {
			return err
		}

		terceroID := req.TerceroID
		if terceroID == nil {
			terceroID = o.TerceroID
		}
		listaID := req.ListaPrecioID
		if listaID == nil {
			listaID = o.ListaPrecioID
		}
		monedaID := req.MonedaID
		if monedaID == nil {
			monedaID = o.MonedaID
		}

		cot := &Cotizacion{
			EmpresaID:              o.EmpresaID,
			SucursalID:             o.SucursalID,
			OportunidadID:          o.ID,
			TerceroID:              terceroID,
			ListaPrecioID:          listaID,
			MonedaID:               monedaID,
			Consecutivo:            consecutivo,
			Version:                maxVersion + 1,
			Estado:                 CotEstadoBorrador,
			FechaEmision:           fechaEmision,
			FechaValidez:           fechaValidez,
			Subtotal:               subtotalSum,
			TotalDescuento:         descSum,
			TotalImpuesto:          impSum,
			Total:                  totalSum,
			CondicionesComerciales: trimPtr(req.CondicionesComerciales),
			Notas:                  trimPtr(req.Notas),
			CreatedBy:              createdBy,
			Detalles:               detalles,
		}
		if err := tx.db.WithContext(ctx).Create(cot).Error; err != nil {
			return err
		}
		creada = cot
		return nil
	})
	if err != nil {
		return nil, mapOportunidadError(err)
	}

	resp := s.toCotizacionResponse(ctx, creada, true)
	return &resp, nil
}

func (s *Service) ListarCotizacionesOportunidad(ctx context.Context, oportunidadID int64) ([]CotizacionResponse, error) {
	if _, err := s.repo.FindOportunidadByID(ctx, oportunidadID); err != nil {
		return nil, mapOportunidadError(err)
	}
	var cots []Cotizacion
	if err := s.repo.db.WithContext(ctx).
		Preload("Detalles").
		Where("oportunidad_id = ?", oportunidadID).
		Order("version DESC, id DESC").
		Find(&cots).Error; err != nil {
		return nil, err
	}
	out := make([]CotizacionResponse, 0, len(cots))
	for i := range cots {
		out = append(out, s.toCotizacionResponse(ctx, &cots[i], true))
	}
	return out, nil
}

func (s *Service) ObtenerCotizacion(ctx context.Context, id int64) (*CotizacionResponse, error) {
	var c Cotizacion
	err := s.repo.db.WithContext(ctx).Preload("Detalles").First(&c, id).Error
	if errors.Is(err, gorm.ErrRecordNotFound) {
		return nil, ErrCotizacionNoEncontrada
	}
	if err != nil {
		return nil, err
	}
	resp := s.toCotizacionResponse(ctx, &c, true)
	return &resp, nil
}

func (s *Service) CambiarEstadoCotizacion(ctx context.Context, id int64, estado string) (*CotizacionResponse, error) {
	var c Cotizacion
	err := s.repo.db.WithContext(ctx).Preload("Detalles").First(&c, id).Error
	if errors.Is(err, gorm.ErrRecordNotFound) {
		return nil, ErrCotizacionNoEncontrada
	}
	if err != nil {
		return nil, err
	}
	if err := s.repo.db.WithContext(ctx).Model(&c).Update("estado", estado).Error; err != nil {
		return nil, err
	}
	c.Estado = estado
	resp := s.toCotizacionResponse(ctx, &c, true)
	return &resp, nil
}

func (s *Service) NuevaVersionCotizacion(ctx context.Context, id int64, actorUserID int64) (*CotizacionResponse, error) {
	var orig Cotizacion
	err := s.repo.db.WithContext(ctx).Preload("Detalles").First(&orig, id).Error
	if errors.Is(err, gorm.ErrRecordNotFound) {
		return nil, ErrCotizacionNoEncontrada
	}
	if err != nil {
		return nil, err
	}

	detalles := make([]CotizacionDetalleInput, 0, len(orig.Detalles))
	for _, d := range orig.Detalles {
		desc := d.DescuentoPct
		imp := d.ImpuestoPct
		detalles = append(detalles, CotizacionDetalleInput{
			ArticuloID:     d.ArticuloID,
			Descripcion:    d.Descripcion,
			Cantidad:       d.Cantidad,
			PrecioUnitario: d.PrecioUnitario,
			DescuentoPct:   &desc,
			ImpuestoPct:    &imp,
		})
	}
	return s.CrearCotizacion(ctx, orig.OportunidadID, actorUserID, CrearCotizacionRequest{
		TerceroID:              orig.TerceroID,
		ListaPrecioID:          orig.ListaPrecioID,
		MonedaID:               orig.MonedaID,
		CondicionesComerciales: orig.CondicionesComerciales,
		Notas:                  orig.Notas,
		Detalles:               detalles,
	})
}

// =====================================================================
// Handlers
// =====================================================================

func (h *Handler) registerCotizacionRoutes(g *gin.RouterGroup) {
	ops := g.Group("/oportunidades")
	ops.GET("/:id/cotizaciones", h.listarCotizacionesOportunidad)
	ops.POST("/:id/cotizaciones", h.crearCotizacion)

	cots := g.Group("/cotizaciones")
	cots.GET("/:id", h.obtenerCotizacion)
	cots.PATCH("/:id/estado", h.cambiarEstadoCotizacion)
	cots.POST("/:id/nueva-version", h.nuevaVersionCotizacion)
}

func (h *Handler) listarCotizacionesOportunidad(c *gin.Context) {
	id, err := parseID64(c, "id")
	if err != nil {
		httpx.RespondError(c, err)
		return
	}
	items, err := h.svc.ListarCotizacionesOportunidad(c.Request.Context(), id)
	if err != nil {
		httpx.RespondError(c, err)
		return
	}
	c.JSON(http.StatusOK, gin.H{"data": items})
}

func (h *Handler) crearCotizacion(c *gin.Context) {
	id, err := parseID64(c, "id")
	if err != nil {
		httpx.RespondError(c, err)
		return
	}
	var req CrearCotizacionRequest
	if err := c.ShouldBindJSON(&req); err != nil {
		httpx.RespondError(c, httpx.BindError(err))
		return
	}
	var actorID int64
	if claims, ok := auth.ClaimsFromContext(c); ok {
		actorID = claims.Sub
	}
	resp, err := h.svc.CrearCotizacion(c.Request.Context(), id, actorID, req)
	if err != nil {
		httpx.RespondError(c, err)
		return
	}
	c.JSON(http.StatusCreated, resp)
}

func (h *Handler) obtenerCotizacion(c *gin.Context) {
	id, err := parseID64(c, "id")
	if err != nil {
		httpx.RespondError(c, err)
		return
	}
	resp, err := h.svc.ObtenerCotizacion(c.Request.Context(), id)
	if err != nil {
		httpx.RespondError(c, err)
		return
	}
	c.JSON(http.StatusOK, resp)
}

func (h *Handler) cambiarEstadoCotizacion(c *gin.Context) {
	id, err := parseID64(c, "id")
	if err != nil {
		httpx.RespondError(c, err)
		return
	}
	var req CambiarEstadoCotizacionRequest
	if err := c.ShouldBindJSON(&req); err != nil {
		httpx.RespondError(c, httpx.BindError(err))
		return
	}
	resp, err := h.svc.CambiarEstadoCotizacion(c.Request.Context(), id, req.Estado)
	if err != nil {
		httpx.RespondError(c, err)
		return
	}
	c.JSON(http.StatusOK, resp)
}

func (h *Handler) nuevaVersionCotizacion(c *gin.Context) {
	id, err := parseID64(c, "id")
	if err != nil {
		httpx.RespondError(c, err)
		return
	}
	var actorID int64
	if claims, ok := auth.ClaimsFromContext(c); ok {
		actorID = claims.Sub
	}
	resp, err := h.svc.NuevaVersionCotizacion(c.Request.Context(), id, actorID)
	if err != nil {
		httpx.RespondError(c, err)
		return
	}
	c.JSON(http.StatusCreated, resp)
}
