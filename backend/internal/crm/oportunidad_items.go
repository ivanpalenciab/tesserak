package crm

import (
	"context"
	"errors"
	"math"
	"net/http"
	"strings"
	"time"

	"github.com/gin-gonic/gin"
	"gorm.io/gorm"

	"tesserak/backend/internal/httpx"
)

var (
	errOportunidadItemNotFound = errors.New("ítem de oportunidad no encontrado")

	ErrOportunidadItemNoEncontrado = httpx.NewError(http.StatusNotFound, "item_no_encontrado", "el ítem de oportunidad no existe")
	ErrArticuloInvalido            = httpx.NewError(http.StatusUnprocessableEntity, "articulo_invalido", "el artículo indicado no existe o no pertenece a la empresa")
	ErrTerceroNoEncontrado         = httpx.NewError(http.StatusNotFound, "tercero_no_encontrado", "el tercero indicado no existe en la empresa")
)

type OportunidadItem struct {
	ID             int64     `gorm:"column:id;primaryKey"`
	EmpresaID      int32     `gorm:"column:empresa_id;not null"`
	OportunidadID  int64     `gorm:"column:oportunidad_id;not null"`
	ArticuloID     int32     `gorm:"column:articulo_id;not null"`
	ListaPrecioID  *int32    `gorm:"column:lista_precio_id"`
	Descripcion    *string   `gorm:"column:descripcion"`
	Cantidad       float64   `gorm:"column:cantidad;not null"`
	PrecioUnitario float64   `gorm:"column:precio_unitario;not null"`
	DescuentoPct   float64   `gorm:"column:descuento_pct;not null"`
	ImpuestoPct    float64   `gorm:"column:impuesto_pct;not null"`
	Subtotal       float64   `gorm:"column:subtotal;not null"`
	Impuesto       float64   `gorm:"column:impuesto;not null"`
	Total          float64   `gorm:"column:total;not null"`
	Notas          *string   `gorm:"column:notas"`
	CreatedAt      time.Time `gorm:"column:created_at"`
	UpdatedAt      time.Time `gorm:"column:updated_at"`
}

func (OportunidadItem) TableName() string { return "crm_oportunidad_items" }

// =====================================================================
// DTOs
// =====================================================================

type CrearOportunidadItemRequest struct {
	ArticuloID     int32    `json:"articulo_id"     binding:"required,gt=0"`
	ListaPrecioID  *int32   `json:"lista_precio_id" binding:"omitnil,gt=0"`
	Descripcion    *string  `json:"descripcion"     binding:"omitnil,max=255"`
	Cantidad       float64  `json:"cantidad"        binding:"required,gt=0"`
	PrecioUnitario *float64 `json:"precio_unitario" binding:"omitnil,gte=0"`
	DescuentoPct   *float64 `json:"descuento_pct"   binding:"omitnil,gte=0,lte=100"`
	ImpuestoPct    *float64 `json:"impuesto_pct"    binding:"omitnil,gte=0,lte=100"`
	Notas          *string  `json:"notas"           binding:"omitnil,max=2000"`
}

type ActualizarOportunidadItemRequest struct {
	ListaPrecioID  *int32   `json:"lista_precio_id" binding:"omitnil,gt=0"`
	Descripcion    *string  `json:"descripcion"     binding:"omitnil,max=255"`
	Cantidad       *float64 `json:"cantidad"        binding:"omitnil,gt=0"`
	PrecioUnitario *float64 `json:"precio_unitario" binding:"omitnil,gte=0"`
	DescuentoPct   *float64 `json:"descuento_pct"   binding:"omitnil,gte=0,lte=100"`
	ImpuestoPct    *float64 `json:"impuesto_pct"    binding:"omitnil,gte=0,lte=100"`
	Notas          *string  `json:"notas"           binding:"omitnil,max=2000"`
}

type OportunidadItemResponse struct {
	ID              int64     `json:"id"`
	EmpresaID       int32     `json:"empresa_id"`
	OportunidadID   int64     `json:"oportunidad_id"`
	ArticuloID      int32     `json:"articulo_id"`
	ArticuloCodigo  string    `json:"articulo_codigo,omitempty"`
	ArticuloNombre  string    `json:"articulo_nombre,omitempty"`
	ListaPrecioID   *int32    `json:"lista_precio_id"`
	Descripcion     *string   `json:"descripcion"`
	Cantidad        float64   `json:"cantidad"`
	PrecioUnitario  float64   `json:"precio_unitario"`
	DescuentoPct    float64   `json:"descuento_pct"`
	ImpuestoPct     float64   `json:"impuesto_pct"`
	Subtotal        float64   `json:"subtotal"`
	Impuesto        float64   `json:"impuesto"`
	Total           float64   `json:"total"`
	StockDisponible float64   `json:"stock_disponible"`
	Notas           *string   `json:"notas"`
	CreatedAt       time.Time `json:"created_at"`
	UpdatedAt       time.Time `json:"updated_at"`
}

type CatalogoArticuloERPQuery struct {
	EmpresaID     int32  `form:"empresa_id"      binding:"required,gt=0"`
	ListaPrecioID int32  `form:"lista_precio_id" binding:"omitempty,gt=0"`
	SucursalID    int32  `form:"sucursal_id"     binding:"omitempty,gt=0"`
	Q             string `form:"q"               binding:"omitempty,max=100"`
	Limit         int    `form:"limit"           binding:"omitempty,gte=1,lte=200"`
}

type CatalogoArticuloERPItem struct {
	ID              int32   `json:"id"`
	Codigo          string  `json:"codigo"`
	Nombre          string  `json:"nombre"`
	TipoArticulo    string  `json:"tipo_articulo"`
	PrecioSugerido  float64 `json:"precio_sugerido"`
	ImpuestoPct     float64 `json:"impuesto_pct"`
	StockDisponible float64 `json:"stock_disponible"`
}

type ResumenERPLealtadCuenta struct {
	CuentaID            int64   `json:"cuenta_id"`
	ProgramaID          int32   `json:"programa_id"`
	ProgramaCodigo      string  `json:"programa_codigo"`
	ProgramaNombre      string  `json:"programa_nombre"`
	Estado              string  `json:"estado"`
	SaldoPuntos         int64   `json:"saldo_puntos"`
	ValorPuntoRedencion float64 `json:"valor_punto_redencion"`
	ValorEquivalente    float64 `json:"valor_equivalente"`
	PermiteRedimir      bool    `json:"permite_redimir"`
}

type ResumenERPVentaItem struct {
	ID          int64     `json:"id"`
	Consecutivo string    `json:"consecutivo"`
	FechaVenta  time.Time `json:"fecha_venta"`
	Estado      string    `json:"estado"`
	Total       float64   `json:"total"`
}

type ResumenERPTerceroResponse struct {
	TerceroID            int64                     `json:"tercero_id"`
	TipoIdentificacion   string                    `json:"tipo_identificacion"`
	NumeroIdentificacion string                    `json:"numero_identificacion"`
	RazonSocial          string                    `json:"razon_social"`
	Email                *string                   `json:"email"`
	Telefono             *string                   `json:"telefono"`
	TotalVentas          int64                     `json:"total_ventas"`
	MontoAcumuladoVentas float64                   `json:"monto_acumulado_ventas"`
	UltimaVentaFecha     *time.Time                `json:"ultima_venta_fecha"`
	VentasRecientes      []ResumenERPVentaItem     `json:"ventas_recientes"`
	TotalPuntosDisponib  int64                     `json:"total_puntos_disponibles"`
	ValorPuntosEstimado  float64                   `json:"valor_puntos_estimado"`
	CuentasLealtad       []ResumenERPLealtadCuenta `json:"cuentas_lealtad"`
}

func calcularTotalesLinea(cantidad, precioUnitario, descuentoPct, impuestoPct float64) (subtotal, descuento, impuesto, total float64) {
	bruto := cantidad * precioUnitario
	descuento = round2(bruto * (descuentoPct / 100.0))
	subtotal = round2(bruto - descuento)
	if subtotal < 0 {
		subtotal = 0
	}
	impuesto = round2(subtotal * (impuestoPct / 100.0))
	total = round2(subtotal + impuesto)
	return subtotal, descuento, impuesto, total
}

func round2(v float64) float64 {
	return math.Round(v*100) / 100
}

// =====================================================================
// Enriquecimiento de OportunidadResponse
// =====================================================================

func (s *Service) enrichOportunidadResponses(ctx context.Context, list []OportunidadResponse) {
	if len(list) == 0 {
		return
	}
	terceroIDs := make([]int64, 0)
	ventaIDs := make([]int64, 0)
	seenT := map[int64]struct{}{}
	seenV := map[int64]struct{}{}

	for i := range list {
		if list[i].TerceroID != nil {
			id := *list[i].TerceroID
			if _, ok := seenT[id]; !ok {
				seenT[id] = struct{}{}
				terceroIDs = append(terceroIDs, id)
			}
		}
		if list[i].VentaID != nil {
			id := *list[i].VentaID
			if _, ok := seenV[id]; !ok {
				seenV[id] = struct{}{}
				ventaIDs = append(ventaIDs, id)
			}
		}
	}

	terceroMap := map[int64]string{}
	if len(terceroIDs) > 0 {
		type rowT struct {
			ID          int64  `gorm:"column:id"`
			RazonSocial string `gorm:"column:razon_social"`
		}
		var rows []rowT
		_ = s.repo.db.WithContext(ctx).
			Table("tercero_maestro").
			Select("id, razon_social").
			Where("id IN ? AND deleted_at IS NULL", terceroIDs).
			Scan(&rows).Error
		for _, r := range rows {
			terceroMap[r.ID] = r.RazonSocial
		}
	}

	ventaMap := map[int64]string{}
	if len(ventaIDs) > 0 {
		type rowV struct {
			ID          int64  `gorm:"column:id"`
			Consecutivo string `gorm:"column:consecutivo"`
		}
		var rows []rowV
		_ = s.repo.db.WithContext(ctx).
			Table("ven_ventas").
			Select("id, consecutivo").
			Where("id IN ? AND deleted_at IS NULL", ventaIDs).
			Scan(&rows).Error
		for _, r := range rows {
			ventaMap[r.ID] = r.Consecutivo
		}
	}

	for i := range list {
		if list[i].TerceroID != nil {
			list[i].TerceroNombre = terceroMap[*list[i].TerceroID]
		}
		if list[i].VentaID != nil {
			list[i].VentaConsecutivo = ventaMap[*list[i].VentaID]
		}
	}
}

// =====================================================================
// Repository helpers para ítems, precios, stock y perfil 360°
// =====================================================================

func (r *Repository) articuloInfoEmpresa(ctx context.Context, empresaID, articuloID int32) (codigo, nombre string, tarifaImpuesto float64, ok bool, err error) {
	type row struct {
		Codigo string  `gorm:"column:codigo"`
		Nombre string  `gorm:"column:nombre"`
		Tarifa float64 `gorm:"column:tarifa"`
	}
	var res row
	tx := r.db.WithContext(ctx).
		Table("articulos a").
		Select("a.codigo, a.nombre, COALESCE(gi.tarifa, 0) AS tarifa").
		Joins("LEFT JOIN grupos_impuesto gi ON gi.id = a.grupo_impuesto_id AND gi.empresa_id = a.empresa_id").
		Where("a.id = ? AND a.empresa_id = ? AND a.deleted_at IS NULL", articuloID, empresaID).
		Limit(1).
		Scan(&res)
	if tx.Error != nil {
		return "", "", 0, false, tx.Error
	}
	if tx.RowsAffected == 0 {
		return "", "", 0, false, nil
	}
	return res.Codigo, res.Nombre, res.Tarifa, true, nil
}

func (r *Repository) precioSugeridoArticulo(ctx context.Context, empresaID, articuloID int32, listaPrecioID *int32, cantidad float64) (float64, error) {
	type row struct {
		Precio float64 `gorm:"column:precio"`
	}
	var res row
	q := r.db.WithContext(ctx).
		Table("lista_precios_detalle lpd").
		Select("lpd.precio").
		Joins("JOIN listas_precios lp ON lp.id = lpd.lista_precio_id").
		Where("lp.empresa_id = ? AND lp.deleted_at IS NULL AND lp.estado = TRUE AND lpd.articulo_id = ?", empresaID, articuloID).
		Where("lpd.cantidad_minima <= ?", cantidad).
		Where("(lpd.vigencia_desde IS NULL OR lpd.vigencia_desde <= CURRENT_DATE) AND (lpd.vigencia_hasta IS NULL OR lpd.vigencia_hasta >= CURRENT_DATE)")
	if listaPrecioID != nil && *listaPrecioID > 0 {
		q = q.Where("lpd.lista_precio_id = ?", *listaPrecioID)
	}
	tx := q.Order("lpd.cantidad_minima DESC, lpd.id DESC").Limit(1).Scan(&res)
	if tx.Error != nil {
		return 0, tx.Error
	}
	return res.Precio, nil
}

func (r *Repository) stockPorArticulos(ctx context.Context, empresaID int32, sucursalID *int32, articuloIDs []int32) (map[int32]float64, error) {
	out := make(map[int32]float64, len(articuloIDs))
	if len(articuloIDs) == 0 {
		return out, nil
	}
	type row struct {
		ArticuloID int32   `gorm:"column:articulo_id"`
		Stock      float64 `gorm:"column:stock"`
	}
	q := r.db.WithContext(ctx).
		Table("inv_stock s").
		Select("s.articulo_id, COALESCE(SUM(s.cantidad), 0) AS stock").
		Joins("JOIN inv_ubicaciones u ON u.id = s.ubicacion_id AND u.empresa_id = s.empresa_id AND u.deleted_at IS NULL AND u.activo = TRUE").
		Where("s.empresa_id = ? AND s.articulo_id IN ?", empresaID, articuloIDs)
	if sucursalID != nil && *sucursalID > 0 {
		q = q.Where("u.sucursal_id = ?", *sucursalID)
	}
	var rows []row
	if err := q.Group("s.articulo_id").Scan(&rows).Error; err != nil {
		return nil, err
	}
	for _, rw := range rows {
		out[rw.ArticuloID] = rw.Stock
	}
	return out, nil
}

func (r *Repository) syncValorEstimadoOportunidad(ctx context.Context, oportunidadID int64) error {
	var total float64
	err := r.db.WithContext(ctx).
		Table("crm_oportunidad_items").
		Select("COALESCE(SUM(total), 0)").
		Where("oportunidad_id = ?", oportunidadID).
		Scan(&total).Error
	if err != nil {
		return err
	}
	return r.db.WithContext(ctx).
		Model(&Oportunidad{}).
		Where("id = ?", oportunidadID).
		Update("valor_estimado", round2(total)).Error
}

func (r *Repository) ListOportunidadItems(ctx context.Context, oportunidadID int64) ([]OportunidadItem, error) {
	var items []OportunidadItem
	err := r.db.WithContext(ctx).
		Where("oportunidad_id = ?", oportunidadID).
		Order("id ASC").
		Find(&items).Error
	return items, err
}

func (r *Repository) FindOportunidadItemByID(ctx context.Context, oportunidadID, itemID int64) (*OportunidadItem, error) {
	var item OportunidadItem
	err := r.db.WithContext(ctx).
		Where("id = ? AND oportunidad_id = ?", itemID, oportunidadID).
		First(&item).Error
	if errors.Is(err, gorm.ErrRecordNotFound) {
		return nil, errOportunidadItemNotFound
	}
	return &item, err
}

// =====================================================================
// Service: Ítems de oportunidad
// =====================================================================

func (s *Service) enrichOportunidadItems(ctx context.Context, empresaID int32, sucursalID *int32, items []OportunidadItem) ([]OportunidadItemResponse, error) {
	resp := make([]OportunidadItemResponse, 0, len(items))
	if len(items) == 0 {
		return resp, nil
	}
	artIDs := make([]int32, 0, len(items))
	seen := map[int32]struct{}{}
	for _, it := range items {
		if _, ok := seen[it.ArticuloID]; !ok {
			seen[it.ArticuloID] = struct{}{}
			artIDs = append(artIDs, it.ArticuloID)
		}
	}

	type artRow struct {
		ID     int32  `gorm:"column:id"`
		Codigo string `gorm:"column:codigo"`
		Nombre string `gorm:"column:nombre"`
	}
	var artRows []artRow
	_ = s.repo.db.WithContext(ctx).
		Table("articulos").
		Select("id, codigo, nombre").
		Where("empresa_id = ? AND id IN ?", empresaID, artIDs).
		Scan(&artRows).Error
	artMap := make(map[int32]artRow, len(artRows))
	for _, a := range artRows {
		artMap[a.ID] = a
	}

	stockMap, _ := s.repo.stockPorArticulos(ctx, empresaID, sucursalID, artIDs)

	for _, it := range items {
		a := artMap[it.ArticuloID]
		resp = append(resp, OportunidadItemResponse{
			ID:              it.ID,
			EmpresaID:       it.EmpresaID,
			OportunidadID:   it.OportunidadID,
			ArticuloID:      it.ArticuloID,
			ArticuloCodigo:  a.Codigo,
			ArticuloNombre:  a.Nombre,
			ListaPrecioID:   it.ListaPrecioID,
			Descripcion:     it.Descripcion,
			Cantidad:        it.Cantidad,
			PrecioUnitario:  it.PrecioUnitario,
			DescuentoPct:    it.DescuentoPct,
			ImpuestoPct:     it.ImpuestoPct,
			Subtotal:        it.Subtotal,
			Impuesto:        it.Impuesto,
			Total:           it.Total,
			StockDisponible: stockMap[it.ArticuloID],
			Notas:           it.Notas,
			CreatedAt:       it.CreatedAt,
			UpdatedAt:       it.UpdatedAt,
		})
	}
	return resp, nil
}

func (s *Service) ListarOportunidadItems(ctx context.Context, oportunidadID int64) ([]OportunidadItemResponse, error) {
	o, err := s.repo.FindOportunidadByID(ctx, oportunidadID)
	if err != nil {
		return nil, mapOportunidadError(err)
	}
	items, err := s.repo.ListOportunidadItems(ctx, oportunidadID)
	if err != nil {
		return nil, err
	}
	return s.enrichOportunidadItems(ctx, o.EmpresaID, o.SucursalID, items)
}

func (s *Service) AgregarOportunidadItem(ctx context.Context, oportunidadID int64, req CrearOportunidadItemRequest) (*OportunidadItemResponse, error) {
	var created OportunidadItem
	var empresaID int32
	var sucursalID *int32

	err := s.repo.WithTx(ctx, func(tx *Repository) error {
		o, err := tx.FindOportunidadByID(ctx, oportunidadID)
		if err != nil {
			return err
		}
		empresaID = o.EmpresaID
		sucursalID = o.SucursalID

		_, _, tarifaDefault, ok, err := tx.articuloInfoEmpresa(ctx, o.EmpresaID, req.ArticuloID)
		if err != nil {
			return err
		}
		if !ok {
			return ErrArticuloInvalido
		}

		listaID := req.ListaPrecioID
		if listaID == nil {
			listaID = o.ListaPrecioID
		}

		var precio float64
		if req.PrecioUnitario != nil {
			precio = *req.PrecioUnitario
		} else {
			p, err := tx.precioSugeridoArticulo(ctx, o.EmpresaID, req.ArticuloID, listaID, req.Cantidad)
			if err != nil {
				return err
			}
			precio = p
		}

		var descPct float64
		if req.DescuentoPct != nil {
			descPct = *req.DescuentoPct
		}
		impPct := tarifaDefault
		if req.ImpuestoPct != nil {
			impPct = *req.ImpuestoPct
		}

		sub, _, imp, tot := calcularTotalesLinea(req.Cantidad, precio, descPct, impPct)
		created = OportunidadItem{
			EmpresaID:      o.EmpresaID,
			OportunidadID:  o.ID,
			ArticuloID:     req.ArticuloID,
			ListaPrecioID:  listaID,
			Descripcion:    trimPtr(req.Descripcion),
			Cantidad:       req.Cantidad,
			PrecioUnitario: precio,
			DescuentoPct:   descPct,
			ImpuestoPct:    impPct,
			Subtotal:       sub,
			Impuesto:       imp,
			Total:          tot,
			Notas:          trimPtr(req.Notas),
		}
		if err := tx.db.WithContext(ctx).Create(&created).Error; err != nil {
			return err
		}
		return tx.syncValorEstimadoOportunidad(ctx, o.ID)
	})
	if err != nil {
		return nil, mapOportunidadError(err)
	}

	enriched, err := s.enrichOportunidadItems(ctx, empresaID, sucursalID, []OportunidadItem{created})
	if err != nil {
		return nil, err
	}
	return &enriched[0], nil
}

func (s *Service) ActualizarOportunidadItem(ctx context.Context, oportunidadID, itemID int64, req ActualizarOportunidadItemRequest) (*OportunidadItemResponse, error) {
	var updated *OportunidadItem
	var empresaID int32
	var sucursalID *int32

	err := s.repo.WithTx(ctx, func(tx *Repository) error {
		o, err := tx.FindOportunidadByID(ctx, oportunidadID)
		if err != nil {
			return err
		}
		empresaID = o.EmpresaID
		sucursalID = o.SucursalID

		it, err := tx.FindOportunidadItemByID(ctx, oportunidadID, itemID)
		if err != nil {
			return err
		}
		if req.ListaPrecioID != nil {
			it.ListaPrecioID = req.ListaPrecioID
		}
		if req.Descripcion != nil {
			it.Descripcion = trimPtr(req.Descripcion)
		}
		if req.Cantidad != nil {
			it.Cantidad = *req.Cantidad
		}
		if req.PrecioUnitario != nil {
			it.PrecioUnitario = *req.PrecioUnitario
		}
		if req.DescuentoPct != nil {
			it.DescuentoPct = *req.DescuentoPct
		}
		if req.ImpuestoPct != nil {
			it.ImpuestoPct = *req.ImpuestoPct
		}
		if req.Notas != nil {
			it.Notas = trimPtr(req.Notas)
		}

		sub, _, imp, tot := calcularTotalesLinea(it.Cantidad, it.PrecioUnitario, it.DescuentoPct, it.ImpuestoPct)
		it.Subtotal = sub
		it.Impuesto = imp
		it.Total = tot

		if err := tx.db.WithContext(ctx).Save(it).Error; err != nil {
			return err
		}
		if err := tx.syncValorEstimadoOportunidad(ctx, o.ID); err != nil {
			return err
		}
		updated = it
		return nil
	})
	if err != nil {
		if errors.Is(err, errOportunidadItemNotFound) {
			return nil, ErrOportunidadItemNoEncontrado
		}
		return nil, mapOportunidadError(err)
	}

	enriched, err := s.enrichOportunidadItems(ctx, empresaID, sucursalID, []OportunidadItem{*updated})
	if err != nil {
		return nil, err
	}
	return &enriched[0], nil
}

func (s *Service) EliminarOportunidadItem(ctx context.Context, oportunidadID, itemID int64) error {
	err := s.repo.WithTx(ctx, func(tx *Repository) error {
		res := tx.db.WithContext(ctx).
			Where("id = ? AND oportunidad_id = ?", itemID, oportunidadID).
			Delete(&OportunidadItem{})
		if res.Error != nil {
			return res.Error
		}
		if res.RowsAffected == 0 {
			return errOportunidadItemNotFound
		}
		return tx.syncValorEstimadoOportunidad(ctx, oportunidadID)
	})
	if errors.Is(err, errOportunidadItemNotFound) {
		return ErrOportunidadItemNoEncontrado
	}
	return err
}

// =====================================================================
// Service: Catálogo ERP enriquecido (artículos + precio sugerido + stock)
// =====================================================================

func (s *Service) ListarCatalogoArticulosERP(ctx context.Context, q CatalogoArticuloERPQuery) ([]CatalogoArticuloERPItem, error) {
	limit := q.Limit
	if limit <= 0 || limit > 200 {
		limit = 50
	}

	type artRow struct {
		ID           int32   `gorm:"column:id"`
		Codigo       string  `gorm:"column:codigo"`
		Nombre       string  `gorm:"column:nombre"`
		TipoArticulo string  `gorm:"column:tipo_articulo"`
		ImpuestoPct  float64 `gorm:"column:impuesto_pct"`
	}
	dbq := s.repo.db.WithContext(ctx).
		Table("articulos a").
		Select("a.id, a.codigo, a.nombre, a.tipo_articulo, COALESCE(gi.tarifa, 0) AS impuesto_pct").
		Joins("LEFT JOIN grupos_impuesto gi ON gi.id = a.grupo_impuesto_id AND gi.empresa_id = a.empresa_id").
		Where("a.empresa_id = ? AND a.deleted_at IS NULL AND a.activo = TRUE", q.EmpresaID)

	if sTerm := strings.TrimSpace(q.Q); sTerm != "" {
		like := "%" + escapeLike(sTerm) + "%"
		dbq = dbq.Where("a.codigo ILIKE ? OR a.nombre ILIKE ?", like, like)
	}

	var rows []artRow
	if err := dbq.Order("a.nombre ASC").Limit(limit).Scan(&rows).Error; err != nil {
		return nil, err
	}
	if len(rows) == 0 {
		return []CatalogoArticuloERPItem{}, nil
	}

	artIDs := make([]int32, 0, len(rows))
	for _, r := range rows {
		artIDs = append(artIDs, r.ID)
	}

	var sucPtr *int32
	if q.SucursalID > 0 {
		v := q.SucursalID
		sucPtr = &v
	}
	stockMap, _ := s.repo.stockPorArticulos(ctx, q.EmpresaID, sucPtr, artIDs)

	var listaPtr *int32
	if q.ListaPrecioID > 0 {
		v := q.ListaPrecioID
		listaPtr = &v
	}

	out := make([]CatalogoArticuloERPItem, 0, len(rows))
	for _, r := range rows {
		precio, _ := s.repo.precioSugeridoArticulo(ctx, q.EmpresaID, r.ID, listaPtr, 1)
		out = append(out, CatalogoArticuloERPItem{
			ID:              r.ID,
			Codigo:          r.Codigo,
			Nombre:          r.Nombre,
			TipoArticulo:    r.TipoArticulo,
			PrecioSugerido:  precio,
			ImpuestoPct:     r.ImpuestoPct,
			StockDisponible: stockMap[r.ID],
		})
	}
	return out, nil
}

// =====================================================================
// Service: Perfil 360° ERP & Lealtad del Tercero
// =====================================================================

func (s *Service) ObtenerResumenERPTercero(ctx context.Context, empresaID int32, terceroID int64) (*ResumenERPTerceroResponse, error) {
	type terceroRow struct {
		ID                   int64   `gorm:"column:id"`
		TipoIdentificacion   string  `gorm:"column:tipo_identificacion"`
		NumeroIdentificacion string  `gorm:"column:numero_identificacion"`
		RazonSocial          string  `gorm:"column:razon_social"`
		Email                *string `gorm:"column:email"`
		Telefono             *string `gorm:"column:telefono"`
	}
	var t terceroRow
	tx := s.repo.db.WithContext(ctx).
		Table("tercero_maestro").
		Select("id, tipo_identificacion, numero_identificacion, razon_social, email, telefono").
		Where("id = ? AND empresa_id = ? AND deleted_at IS NULL", terceroID, empresaID).
		Limit(1).
		Scan(&t)
	if tx.Error != nil {
		return nil, tx.Error
	}
	if tx.RowsAffected == 0 {
		return nil, ErrTerceroNoEncontrado
	}

	// Resumen de ventas del tercero en la empresa (excluye anuladas)
	type ventasAgg struct {
		TotalVentas    int64      `gorm:"column:total_ventas"`
		MontoAcumulado float64    `gorm:"column:monto_acumulado"`
		UltimaVenta    *time.Time `gorm:"column:ultima_venta"`
	}
	var agg ventasAgg
	_ = s.repo.db.WithContext(ctx).
		Table("ven_ventas").
		Select("COUNT(*) AS total_ventas, COALESCE(SUM(total), 0) AS monto_acumulado, MAX(fecha_venta) AS ultima_venta").
		Where("empresa_id = ? AND cliente_id = ? AND deleted_at IS NULL AND estado <> 'ANULADA'", empresaID, terceroID).
		Scan(&agg).Error

	var recientes []ResumenERPVentaItem
	_ = s.repo.db.WithContext(ctx).
		Table("ven_ventas").
		Select("id, consecutivo, fecha_venta, estado, total").
		Where("empresa_id = ? AND cliente_id = ? AND deleted_at IS NULL", empresaID, terceroID).
		Order("fecha_venta DESC, id DESC").
		Limit(5).
		Scan(&recientes).Error
	if recientes == nil {
		recientes = []ResumenERPVentaItem{}
	}

	// Cuentas de lealtad del miembro (por identificación) en programas adheridos a la empresa
	type cuentaRow struct {
		CuentaID            int64   `gorm:"column:cuenta_id"`
		ProgramaID          int32   `gorm:"column:programa_id"`
		ProgramaCodigo      string  `gorm:"column:programa_codigo"`
		ProgramaNombre      string  `gorm:"column:programa_nombre"`
		Estado              string  `gorm:"column:estado"`
		SaldoPuntos         int64   `gorm:"column:saldo_puntos"`
		ValorPuntoRedencion float64 `gorm:"column:valor_punto_redencion"`
		PermiteRedimir      bool    `gorm:"column:permite_redimir"`
	}
	var cuentasRows []cuentaRow
	_ = s.repo.db.WithContext(ctx).
		Table("lealtad_cuentas c").
		Select(`c.id AS cuenta_id, c.programa_id, p.codigo AS programa_codigo, p.nombre AS programa_nombre,
			c.estado, c.saldo_puntos, p.valor_punto_redencion, pe.permite_redimir`).
		Joins("JOIN lealtad_miembros m ON m.id = c.miembro_id").
		Joins("JOIN lealtad_programas p ON p.id = c.programa_id AND p.deleted_at IS NULL").
		Joins("JOIN lealtad_programa_empresas pe ON pe.programa_id = p.id AND pe.empresa_id = ? AND pe.activo = TRUE", empresaID).
		Where("upper(m.tipo_identificacion) = upper(?) AND lower(m.numero_identificacion) = lower(?)", t.TipoIdentificacion, t.NumeroIdentificacion).
		Order("pe.es_programa_principal DESC, c.saldo_puntos DESC").
		Scan(&cuentasRows).Error

	cuentas := make([]ResumenERPLealtadCuenta, 0, len(cuentasRows))
	var totalPuntos int64
	var valorEstimado float64
	for _, cr := range cuentasRows {
		val := round2(float64(cr.SaldoPuntos) * cr.ValorPuntoRedencion)
		cuentas = append(cuentas, ResumenERPLealtadCuenta{
			CuentaID:            cr.CuentaID,
			ProgramaID:          cr.ProgramaID,
			ProgramaCodigo:      cr.ProgramaCodigo,
			ProgramaNombre:      cr.ProgramaNombre,
			Estado:              cr.Estado,
			SaldoPuntos:         cr.SaldoPuntos,
			ValorPuntoRedencion: cr.ValorPuntoRedencion,
			ValorEquivalente:    val,
			PermiteRedimir:      cr.PermiteRedimir,
		})
		if cr.Estado == "ACTIVA" {
			totalPuntos += cr.SaldoPuntos
			valorEstimado = round2(valorEstimado + val)
		}
	}

	return &ResumenERPTerceroResponse{
		TerceroID:            t.ID,
		TipoIdentificacion:   t.TipoIdentificacion,
		NumeroIdentificacion: t.NumeroIdentificacion,
		RazonSocial:          t.RazonSocial,
		Email:                t.Email,
		Telefono:             t.Telefono,
		TotalVentas:          agg.TotalVentas,
		MontoAcumuladoVentas: round2(agg.MontoAcumulado),
		UltimaVentaFecha:     agg.UltimaVenta,
		VentasRecientes:      recientes,
		TotalPuntosDisponib:  totalPuntos,
		ValorPuntosEstimado:  valorEstimado,
		CuentasLealtad:       cuentas,
	}, nil
}

// =====================================================================
// Handlers
// =====================================================================

func (h *Handler) registerOportunidadERPRoutes(g *gin.RouterGroup) {
	ops := g.Group("/oportunidades")
	ops.GET("/:id/items", h.listarOportunidadItems)
	ops.POST("/:id/items", h.agregarOportunidadItem)
	ops.PATCH("/:id/items/:itemId", h.actualizarOportunidadItem)
	ops.DELETE("/:id/items/:itemId", h.eliminarOportunidadItem)

	g.GET("/erp/catalogo-articulos", h.listarCatalogoArticulosERP)
	g.GET("/terceros/:terceroId/resumen-erp", h.obtenerResumenERPTercero)
}

func (h *Handler) listarOportunidadItems(c *gin.Context) {
	id, err := parseID64(c, "id")
	if err != nil {
		httpx.RespondError(c, err)
		return
	}
	items, err := h.svc.ListarOportunidadItems(c.Request.Context(), id)
	if err != nil {
		httpx.RespondError(c, err)
		return
	}
	c.JSON(http.StatusOK, gin.H{"data": items})
}

func (h *Handler) agregarOportunidadItem(c *gin.Context) {
	id, err := parseID64(c, "id")
	if err != nil {
		httpx.RespondError(c, err)
		return
	}
	var req CrearOportunidadItemRequest
	if err := c.ShouldBindJSON(&req); err != nil {
		httpx.RespondError(c, httpx.BindError(err))
		return
	}
	resp, err := h.svc.AgregarOportunidadItem(c.Request.Context(), id, req)
	if err != nil {
		httpx.RespondError(c, err)
		return
	}
	c.JSON(http.StatusCreated, resp)
}

func (h *Handler) actualizarOportunidadItem(c *gin.Context) {
	id, err := parseID64(c, "id")
	if err != nil {
		httpx.RespondError(c, err)
		return
	}
	itemID, err := parseID64(c, "itemId")
	if err != nil {
		httpx.RespondError(c, err)
		return
	}
	var req ActualizarOportunidadItemRequest
	if err := c.ShouldBindJSON(&req); err != nil {
		httpx.RespondError(c, httpx.BindError(err))
		return
	}
	resp, err := h.svc.ActualizarOportunidadItem(c.Request.Context(), id, itemID, req)
	if err != nil {
		httpx.RespondError(c, err)
		return
	}
	c.JSON(http.StatusOK, resp)
}

func (h *Handler) eliminarOportunidadItem(c *gin.Context) {
	id, err := parseID64(c, "id")
	if err != nil {
		httpx.RespondError(c, err)
		return
	}
	itemID, err := parseID64(c, "itemId")
	if err != nil {
		httpx.RespondError(c, err)
		return
	}
	if err := h.svc.EliminarOportunidadItem(c.Request.Context(), id, itemID); err != nil {
		httpx.RespondError(c, err)
		return
	}
	c.Status(http.StatusNoContent)
}

func (h *Handler) listarCatalogoArticulosERP(c *gin.Context) {
	var q CatalogoArticuloERPQuery
	if err := c.ShouldBindQuery(&q); err != nil {
		httpx.RespondError(c, httpx.BindError(err))
		return
	}
	items, err := h.svc.ListarCatalogoArticulosERP(c.Request.Context(), q)
	if err != nil {
		httpx.RespondError(c, err)
		return
	}
	c.JSON(http.StatusOK, gin.H{"data": items})
}

func (h *Handler) obtenerResumenERPTercero(c *gin.Context) {
	terceroID, err := parseID64(c, "terceroId")
	if err != nil {
		httpx.RespondError(c, err)
		return
	}
	var q struct {
		EmpresaID int32 `form:"empresa_id" binding:"required,gt=0"`
	}
	if err := c.ShouldBindQuery(&q); err != nil {
		httpx.RespondError(c, httpx.BindError(err))
		return
	}
	resp, err := h.svc.ObtenerResumenERPTercero(c.Request.Context(), q.EmpresaID, terceroID)
	if err != nil {
		httpx.RespondError(c, err)
		return
	}
	c.JSON(http.StatusOK, resp)
}
