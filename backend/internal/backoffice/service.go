package backoffice

import (
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"math"
	"net/http"
	"strings"
	"time"

	"github.com/jackc/pgx/v5/pgconn"
	"golang.org/x/crypto/bcrypt"
	"gorm.io/gorm"
	"gorm.io/gorm/clause"

	"tesserak/backend/internal/httpx"
	"tesserak/backend/internal/lealtad"
	"tesserak/backend/internal/terceros"
)

var (
	ErrEmpresaNoEncontrada    = httpx.NewError(http.StatusNotFound, "empresa_no_encontrada", "la empresa indicada no existe")
	ErrNITDuplicado           = httpx.NewError(http.StatusConflict, "identificador_fiscal_duplicado", "ya existe una empresa activa con ese identificador fiscal")
	ErrOperadorNoEncontrado   = httpx.NewError(http.StatusNotFound, "operador_no_encontrado", "el operador de plataforma no existe")
	ErrOperadorDuplicado      = httpx.NewError(http.StatusConflict, "operador_duplicado", "ya existe un operador activo con ese nombre de usuario o correo")
	ErrAutoModificacion       = httpx.NewError(http.StatusConflict, "operacion_no_permitida", "no puedes desactivar ni eliminar tu propia cuenta de operador")
	ErrRolNoEncontrado        = httpx.NewError(http.StatusBadRequest, "rol_invalido", "el rol de plataforma indicado no existe o está inactivo")
	ErrUsuarioClienteDuplicado = httpx.NewError(http.StatusConflict, "usuario_cliente_duplicado", "el correo o nombre de usuario del administrador inicial ya existe")
)

type Service struct {
	db        *gorm.DB
	jwtSecret string
}

func NewService(db *gorm.DB, jwtSecret string) *Service {
	return &Service{db: db, jwtSecret: jwtSecret}
}

// =====================================================================
// Auditoría inmutable
// =====================================================================

func (s *Service) registrarAuditoria(
	ctx context.Context,
	tx *gorm.DB,
	operadorID int64,
	empresaID *int32,
	accion, entidadTipo string,
	entidadID *int64,
	detalle any,
	ip string,
) {
	if tx == nil {
		tx = s.db
	}
	rawJSON := "{}"
	if detalle != nil {
		if b, err := json.Marshal(detalle); err == nil {
			rawJSON = string(b)
		}
	}
	var ipPtr *string
	ipTrim := strings.TrimSpace(ip)
	if ipTrim != "" {
		ipPtr = &ipTrim
	}
	row := PlataformaAuditoria{
		PlataformaUsuarioID: operadorID,
		EmpresaObjetivoID:   empresaID,
		Accion:              accion,
		EntidadTipo:         entidadTipo,
		EntidadID:           entidadID,
		DetalleJSON:         rawJSON,
		IPOrigen:            ipPtr,
		CreatedAt:           time.Now().UTC(),
	}
	_ = tx.WithContext(ctx).Create(&row).Error
}

// =====================================================================
// Autenticación separada de Control Plane
// =====================================================================

func (s *Service) Login(ctx context.Context, req LoginRequest, ip string) (*LoginResponse, error) {
	ident := strings.ToLower(strings.TrimSpace(req.Identificador))
	if ident == "" {
		return nil, ErrPlatformCredenciales
	}

	var u PlataformaUsuario
	err := s.db.WithContext(ctx).
		Preload("Rol").
		Where("(lower(email) = ? OR lower(nombre_usuario) = ?) AND deleted_at IS NULL", ident, ident).
		First(&u).Error
	if err != nil {
		if errors.Is(err, gorm.ErrRecordNotFound) {
			return nil, ErrPlatformCredenciales
		}
		return nil, err
	}

	if err := bcrypt.CompareHashAndPassword([]byte(u.PasswordHash), []byte(req.Password)); err != nil {
		return nil, ErrPlatformCredenciales
	}
	if !u.Activo || (u.Rol != nil && !u.Rol.Activo) {
		return nil, ErrPlatformUsuarioInactivo
	}

	permisos, err := s.permisosDeRol(ctx, u.RolID)
	if err != nil {
		return nil, err
	}

	now := time.Now().UTC()
	_ = s.db.WithContext(ctx).Model(&PlataformaUsuario{}).Where("id = ?", u.ID).Update("ultimo_login_at", now).Error
	u.UltimoLoginAt = &now

	rolCodigo := ""
	rolNombre := ""
	if u.Rol != nil {
		rolCodigo = u.Rol.Codigo
		rolNombre = u.Rol.Nombre
	}

	claims := PlatformClaims{
		Sub:           u.ID,
		UUID:          u.UUID,
		Scope:         ScopePlatform,
		Rol:           rolCodigo,
		Permisos:      permisos,
		NombreUsuario: u.NombreUsuario,
		Email:         u.Email,
		Iat:           now.Unix(),
		Exp:           now.Add(platformTokenTTL).Unix(),
	}
	token, err := SignPlatformJWT(claims, s.jwtSecret)
	if err != nil {
		return nil, err
	}

	uid := u.ID
	s.registrarAuditoria(ctx, s.db, u.ID, nil, "BACKOFFICE_LOGIN", "plataforma_usuarios", &uid, map[string]any{
		"nombre_usuario": u.NombreUsuario,
	}, ip)

	return &LoginResponse{
		AccessToken: token,
		TokenType:   "Bearer",
		ExpiresIn:   int64(platformTokenTTL.Seconds()),
		Operador: OperadorDTO{
			ID:            u.ID,
			UUID:          u.UUID,
			RolID:         u.RolID,
			RolCodigo:     rolCodigo,
			RolNombre:     rolNombre,
			Permisos:      permisos,
			NombreUsuario: u.NombreUsuario,
			Nombres:       u.Nombres,
			Apellidos:     u.Apellidos,
			Email:         u.Email,
			MFAHabilitado: u.MFAHabilitado,
			Activo:        u.Activo,
			UltimoLoginAt: u.UltimoLoginAt,
			CreatedAt:     u.CreatedAt,
		},
	}, nil
}

func (s *Service) Me(ctx context.Context, claims *PlatformClaims) (*OperadorDTO, error) {
	var u PlataformaUsuario
	if err := s.db.WithContext(ctx).Preload("Rol").Where("id = ? AND deleted_at IS NULL", claims.Sub).First(&u).Error; err != nil {
		if errors.Is(err, gorm.ErrRecordNotFound) {
			return nil, ErrPlatformNoAutenticado
		}
		return nil, err
	}
	permisos, err := s.permisosDeRol(ctx, u.RolID)
	if err != nil {
		return nil, err
	}
	rolCodigo, rolNombre := "", ""
	if u.Rol != nil {
		rolCodigo = u.Rol.Codigo
		rolNombre = u.Rol.Nombre
	}
	return &OperadorDTO{
		ID:            u.ID,
		UUID:          u.UUID,
		RolID:         u.RolID,
		RolCodigo:     rolCodigo,
		RolNombre:     rolNombre,
		Permisos:      permisos,
		NombreUsuario: u.NombreUsuario,
		Nombres:       u.Nombres,
		Apellidos:     u.Apellidos,
		Email:         u.Email,
		MFAHabilitado: u.MFAHabilitado,
		Activo:        u.Activo,
		UltimoLoginAt: u.UltimoLoginAt,
		CreatedAt:     u.CreatedAt,
	}, nil
}

func (s *Service) permisosDeRol(ctx context.Context, rolID int32) ([]string, error) {
	var permisos []string
	err := s.db.WithContext(ctx).
		Table("plataforma_rol_permisos prp").
		Select("pp.codigo").
		Joins("JOIN plataforma_permisos pp ON pp.id = prp.permiso_id").
		Where("prp.rol_id = ?", rolID).
		Order("pp.id ASC").
		Pluck("pp.codigo", &permisos).Error
	if permisos == nil {
		permisos = []string{}
	}
	return permisos, err
}

// =====================================================================
// Dashboard KPIs
// =====================================================================

func (s *Service) ObtenerResumen(ctx context.Context) (*ResumenPlataformaResponse, error) {
	var res ResumenPlataformaResponse
	_ = s.db.WithContext(ctx).Table("empresas").Where("deleted_at IS NULL").Count(&res.TotalEmpresas).Error
	_ = s.db.WithContext(ctx).Table("empresas").Where("deleted_at IS NULL AND activo = TRUE").Count(&res.EmpresasActivas).Error
	_ = s.db.WithContext(ctx).Table("usuarios").Where("deleted_at IS NULL").Count(&res.TotalUsuariosCliente).Error
	_ = s.db.WithContext(ctx).Table("lealtad_programas").Where("deleted_at IS NULL").Count(&res.TotalPlanesLealtad).Error
	_ = s.db.WithContext(ctx).Table("plataforma_usuarios").Where("deleted_at IS NULL AND activo = TRUE").Count(&res.OperadoresActivos).Error
	return &res, nil
}

// =====================================================================
// Empresas (Onboarding completo) y Módulos por Empresa
// =====================================================================

func (s *Service) ListarCatalogoModulos(ctx context.Context) ([]Modulo, error) {
	var items []Modulo
	err := s.db.WithContext(ctx).Where("activo = TRUE").Order("orden ASC, id ASC").Find(&items).Error
	return items, err
}

func (s *Service) ListarMonedas(ctx context.Context) ([]lealtad.MonedaResponse, error) {
	var rows []lealtad.MonedaRef
	err := s.db.WithContext(ctx).
		Order("CASE WHEN codigo_iso = 'COP' THEN 0 ELSE 1 END, codigo_iso ASC").
		Find(&rows).Error
	if err != nil {
		return nil, err
	}
	out := make([]lealtad.MonedaResponse, 0, len(rows))
	for _, m := range rows {
		out = append(out, lealtad.MonedaResponse{
			ID:           m.ID,
			CodigoISO:    m.CodigoISO,
			NombreMoneda: m.NombreMoneda,
			Simbolo:      m.Simbolo,
		})
	}
	return out, nil
}

func (s *Service) ListarEmpresas(ctx context.Context, search string) ([]EmpresaBackofficeDTO, error) {
	q := s.db.WithContext(ctx).
		Table("empresas e").
		Select(`
			e.id, e.nombre_legal, e.razon_social, e.identificador_fiscal,
			e.email, e.direccion, e.activo, e.created_at,
			(SELECT COUNT(*) FROM sucursales s WHERE s.empresa_id = e.id AND s.deleted_at IS NULL) AS total_sucursales,
			(SELECT COUNT(*) FROM usuarios u WHERE u.empresa_id = e.id AND u.deleted_at IS NULL) AS total_usuarios,
			(SELECT COUNT(*) FROM modulo_empresa me WHERE me.empresa_id = e.id AND me.activo = TRUE) AS modulos_activos_count
		`).
		Where("e.deleted_at IS NULL")

	if qStr := strings.TrimSpace(search); qStr != "" {
		like := "%" + strings.ToLower(qStr) + "%"
		q = q.Where("lower(e.razon_social) LIKE ? OR lower(e.nombre_legal) LIKE ? OR lower(e.identificador_fiscal) LIKE ?", like, like, like)
	}

	var rows []EmpresaBackofficeDTO
	if err := q.Order("e.id DESC").Scan(&rows).Error; err != nil {
		return nil, err
	}
	if rows == nil {
		return []EmpresaBackofficeDTO{}, nil
	}

	if err := s.adjuntarModulosEmpresas(ctx, rows); err != nil {
		return nil, err
	}
	return rows, nil
}

func (s *Service) adjuntarModulosEmpresas(ctx context.Context, empresas []EmpresaBackofficeDTO) error {
	if len(empresas) == 0 {
		return nil
	}
	var catalogo []Modulo
	if err := s.db.WithContext(ctx).Where("activo = TRUE").Order("orden ASC, id ASC").Find(&catalogo).Error; err != nil {
		return err
	}

	empIDs := make([]int32, 0, len(empresas))
	for _, e := range empresas {
		empIDs = append(empIDs, e.ID)
	}

	type meRow struct {
		EmpresaID int32
		ModuloID  int32
		Activo    bool
	}
	var asignaciones []meRow
	if err := s.db.WithContext(ctx).
		Table("modulo_empresa").
		Select("empresa_id, modulo_id, activo").
		Where("empresa_id IN ?", empIDs).
		Scan(&asignaciones).Error; err != nil {
		return err
	}

	estadoMap := make(map[int32]map[int32]bool, len(empresas))
	for _, a := range asignaciones {
		if estadoMap[a.EmpresaID] == nil {
			estadoMap[a.EmpresaID] = make(map[int32]bool)
		}
		estadoMap[a.EmpresaID][a.ModuloID] = a.Activo
	}

	for i := range empresas {
		mods := make([]ModuloEmpresaResumenDTO, 0, len(catalogo))
		activos := int64(0)
		empEstados := estadoMap[empresas[i].ID]
		for _, m := range catalogo {
			activo := empEstados != nil && empEstados[m.ID]
			if activo {
				activos++
			}
			mods = append(mods, ModuloEmpresaResumenDTO{
				ModuloID: m.ID,
				Codigo:   m.Codigo,
				Nombre:   m.Nombre,
				Activo:   activo,
			})
		}
		empresas[i].Modulos = mods
		empresas[i].ModulosActivosCount = activos
	}
	return nil
}

func (s *Service) CrearEmpresaOnboarding(ctx context.Context, claims *PlatformClaims, req CrearEmpresaOnboardingRequest, ip string) (*EmpresaBackofficeDTO, error) {
	var empID int32
	now := time.Now().UTC()

	err := s.db.WithContext(ctx).Transaction(func(tx *gorm.DB) error {
		// 1. Crear empresa
		empRow := map[string]any{
			"nombre_legal":         strings.TrimSpace(req.NombreLegal),
			"razon_social":         strings.TrimSpace(req.RazonSocial),
			"identificador_fiscal": strings.TrimSpace(req.IdentificadorFiscal),
			"email":                trimPtr(req.Email),
			"direccion":            trimPtr(req.Direccion),
			"activo":               true,
			"created_at":           now,
			"updated_at":           now,
		}
		if err := tx.Table("empresas").Create(&empRow).Error; err != nil {
			if isUniqueErr(err) {
				return ErrNITDuplicado
			}
			return err
		}
		if err := tx.Raw(
			`SELECT id FROM empresas WHERE identificador_fiscal = ? AND deleted_at IS NULL ORDER BY id DESC LIMIT 1`,
			strings.TrimSpace(req.IdentificadorFiscal),
		).Scan(&empID).Error; err != nil {
			return err
		}

		// 2. Crear sucursal principal
		sucNombre := "Sede principal"
		if req.NombreSucursal != nil && strings.TrimSpace(*req.NombreSucursal) != "" {
			sucNombre = strings.TrimSpace(*req.NombreSucursal)
		}
		var sucID int32
		if err := tx.Raw(
			`INSERT INTO sucursales (empresa_id, nombre, direccion, activo, created_at, updated_at)
			 VALUES (?, ?, ?, TRUE, ?, ?) RETURNING id`,
			empID, sucNombre, trimPtr(req.Direccion), now, now,
		).Scan(&sucID).Error; err != nil {
			return err
		}

		// 3. Crear ubicación de inventario por defecto BOD-<sucursal_id>
		codUbic := fmt.Sprintf("BOD-%d", sucID)
		nomUbic := fmt.Sprintf("Bodega Principal - %s", sucNombre)
		if err := tx.Exec(
			`INSERT INTO inv_ubicaciones (empresa_id, sucursal_id, codigo, nombre, activo, created_at, updated_at)
			 VALUES (?, ?, ?, ?, TRUE, ?, ?)`,
			empID, sucID, codUbic, nomUbic, now, now,
		).Error; err != nil {
			return err
		}

		// 4. Crear Consumidor Final (CC 222222222222, rol CLIENTE)
		if _, err := terceros.AsegurarConsumidorFinalTx(ctx, tx, empID); err != nil {
			return err
		}

		// 5. Activar módulos seleccionados (si viene vacío, activa todos los módulos activos)
		var modulos []Modulo
		if err := tx.Where("activo = TRUE").Find(&modulos).Error; err != nil {
			return err
		}
		selectedSet := make(map[int32]bool)
		if len(req.ModuloIDs) > 0 {
			for _, mid := range req.ModuloIDs {
				selectedSet[mid] = true
			}
		}
		opID := claims.Sub
		for _, m := range modulos {
			activo := len(req.ModuloIDs) == 0 || selectedSet[m.ID]
			var fechaDes *time.Time
			if !activo {
				fechaDes = &now
			}
			me := ModuloEmpresa{
				EmpresaID:             empID,
				ModuloID:              m.ID,
				Activo:                activo,
				FechaActivacion:       now,
				FechaDesactivacion:    fechaDes,
				UpdatedByPlataformaID: &opID,
				CreatedAt:             now,
				UpdatedAt:             now,
			}
			if err := tx.Create(&me).Error; err != nil {
				return err
			}
		}

		// 6. Crear primer usuario ADMINISTRADOR de la empresa (opcional)
		if req.AdminInicial != nil {
			hash, err := bcrypt.GenerateFromPassword([]byte(req.AdminInicial.Password), bcrypt.DefaultCost)
			if err != nil {
				return err
			}
			var userID int64
			if err := tx.Raw(
				`INSERT INTO usuarios (empresa_id, nombre_usuario, nombres, apellidos, email, password_hash, activo, created_at, updated_at)
				 VALUES (?, ?, ?, ?, ?, ?, TRUE, ?, ?) RETURNING id`,
				empID,
				strings.TrimSpace(req.AdminInicial.NombreUsuario),
				strings.TrimSpace(req.AdminInicial.Nombres),
				strings.TrimSpace(req.AdminInicial.Apellidos),
				strings.ToLower(strings.TrimSpace(req.AdminInicial.Email)),
				string(hash),
				now, now,
			).Scan(&userID).Error; err != nil {
				if isUniqueErr(err) {
					return ErrUsuarioClienteDuplicado
				}
				return err
			}

			if err := tx.Exec(
				`INSERT INTO usuario_sucursales (usuario_id, sucursal_id, empresa_id, es_principal) VALUES (?, ?, ?, TRUE)`,
				userID, sucID, empID,
			).Error; err != nil {
				return err
			}

			if err := tx.Exec(
				`INSERT INTO usuario_roles (usuario_id, rol_id)
				 SELECT ?, id FROM roles_sistema WHERE upper(codigo) = 'ADMINISTRADOR' AND activo = TRUE LIMIT 1`,
				userID,
			).Error; err != nil {
				return err
			}
		}

		// 7. Auditoría
		eid64 := int64(empID)
		s.registrarAuditoria(ctx, tx, claims.Sub, &empID, "EMPRESA_CREADA", "empresas", &eid64, map[string]any{
			"razon_social":         req.RazonSocial,
			"identificador_fiscal": req.IdentificadorFiscal,
			"con_admin_inicial":    req.AdminInicial != nil,
		}, ip)
		return nil
	})
	if err != nil {
		return nil, err
	}

	list, err := s.ListarEmpresas(ctx, req.IdentificadorFiscal)
	if err != nil {
		return nil, err
	}
	for i := range list {
		if list[i].ID == empID {
			return &list[i], nil
		}
	}
	return nil, ErrEmpresaNoEncontrada
}

func (s *Service) ActualizarEmpresa(ctx context.Context, claims *PlatformClaims, empID int32, req ActualizarEmpresaBackofficeRequest, ip string) (*EmpresaBackofficeDTO, error) {
	updates := map[string]any{"updated_at": time.Now().UTC()}
	if req.NombreLegal != nil {
		updates["nombre_legal"] = strings.TrimSpace(*req.NombreLegal)
	}
	if req.RazonSocial != nil {
		updates["razon_social"] = strings.TrimSpace(*req.RazonSocial)
	}
	if req.IdentificadorFiscal != nil {
		updates["identificador_fiscal"] = strings.TrimSpace(*req.IdentificadorFiscal)
	}
	if req.Email != nil {
		updates["email"] = trimPtr(req.Email)
	}
	if req.Direccion != nil {
		updates["direccion"] = trimPtr(req.Direccion)
	}
	if req.Activo != nil {
		updates["activo"] = *req.Activo
	}

	res := s.db.WithContext(ctx).Table("empresas").Where("id = ? AND deleted_at IS NULL", empID).Updates(updates)
	if res.Error != nil {
		if isUniqueErr(res.Error) {
			return nil, ErrNITDuplicado
		}
		return nil, res.Error
	}
	if res.RowsAffected == 0 {
		return nil, ErrEmpresaNoEncontrada
	}

	eid64 := int64(empID)
	s.registrarAuditoria(ctx, s.db, claims.Sub, &empID, "EMPRESA_ACTUALIZADA", "empresas", &eid64, updates, ip)

	var out EmpresaBackofficeDTO
	err := s.db.WithContext(ctx).
		Table("empresas e").
		Select(`
			e.id, e.nombre_legal, e.razon_social, e.identificador_fiscal,
			e.email, e.direccion, e.activo, e.created_at,
			(SELECT COUNT(*) FROM sucursales s WHERE s.empresa_id = e.id AND s.deleted_at IS NULL) AS total_sucursales,
			(SELECT COUNT(*) FROM usuarios u WHERE u.empresa_id = e.id AND u.deleted_at IS NULL) AS total_usuarios,
			(SELECT COUNT(*) FROM modulo_empresa me WHERE me.empresa_id = e.id AND me.activo = TRUE) AS modulos_activos_count
		`).
		Where("e.id = ? AND e.deleted_at IS NULL", empID).
		Scan(&out).Error
	if err != nil {
		return nil, err
	}
	slice := []EmpresaBackofficeDTO{out}
	if err := s.adjuntarModulosEmpresas(ctx, slice); err != nil {
		return nil, err
	}
	return &slice[0], nil
}

func (s *Service) ListarModulosEmpresa(ctx context.Context, empresaID int32) ([]ModuloEmpresaDTO, error) {
	var exists int64
	_ = s.db.WithContext(ctx).Table("empresas").Where("id = ? AND deleted_at IS NULL", empresaID).Count(&exists).Error
	if exists == 0 {
		return nil, ErrEmpresaNoEncontrada
	}

	var rows []ModuloEmpresaDTO
	err := s.db.WithContext(ctx).
		Table("modulos m").
		Select(`
			m.id AS modulo_id, m.codigo, m.nombre, m.descripcion,
			COALESCE(me.activo, FALSE) AS activo,
			me.fecha_activacion, me.fecha_desactivacion
		`).
		Joins("LEFT JOIN modulo_empresa me ON me.modulo_id = m.id AND me.empresa_id = ?", empresaID).
		Where("m.activo = TRUE").
		Order("m.orden ASC, m.id ASC").
		Scan(&rows).Error
	if rows == nil {
		rows = []ModuloEmpresaDTO{}
	}
	return rows, err
}

func (s *Service) ActualizarModulosEmpresa(ctx context.Context, claims *PlatformClaims, empresaID int32, req ActualizarModulosEmpresaRequest, ip string) ([]ModuloEmpresaDTO, error) {
	var exists int64
	_ = s.db.WithContext(ctx).Table("empresas").Where("id = ? AND deleted_at IS NULL", empresaID).Count(&exists).Error
	if exists == 0 {
		return nil, ErrEmpresaNoEncontrada
	}

	now := time.Now().UTC()
	opID := claims.Sub

	err := s.db.WithContext(ctx).Transaction(func(tx *gorm.DB) error {
		for _, item := range req.Modulos {
			var fechaDes *time.Time
			if !item.Activo {
				fechaDes = &now
			}
			me := ModuloEmpresa{
				EmpresaID:             empresaID,
				ModuloID:              item.ModuloID,
				Activo:                item.Activo,
				FechaActivacion:       now,
				FechaDesactivacion:    fechaDes,
				UpdatedByPlataformaID: &opID,
				CreatedAt:             now,
				UpdatedAt:             now,
			}
			if err := tx.Clauses(clause.OnConflict{
				Columns: []clause.Column{{Name: "empresa_id"}, {Name: "modulo_id"}},
				DoUpdates: clause.Assignments(map[string]any{
					"activo":                   item.Activo,
					"fecha_activacion":         gorm.Expr("CASE WHEN ? THEN now() ELSE modulo_empresa.fecha_activacion END", item.Activo),
					"fecha_desactivacion":      fechaDes,
					"updated_by_plataforma_id": opID,
					"updated_at":               now,
				}),
			}).Create(&me).Error; err != nil {
				return err
			}
		}

		eid64 := int64(empresaID)
		s.registrarAuditoria(ctx, tx, claims.Sub, &empresaID, "MODULOS_ACTUALIZADOS", "modulo_empresa", &eid64, map[string]any{
			"modulos": req.Modulos,
		}, ip)
		return nil
	})
	if err != nil {
		return nil, err
	}

	return s.ListarModulosEmpresa(ctx, empresaID)
}

// =====================================================================
// Administración de Planes del Sistema (Lealtad global / todos los planes)
// =====================================================================

func (s *Service) ListarPlanesSistema(ctx context.Context, search, alcance, estado string) ([]lealtad.ProgramaResponse, error) {
	q := s.db.WithContext(ctx).
		Model(&lealtad.Programa{}).
		Preload("Moneda").
		Preload("EmpresaPropietaria").
		Preload("UsuarioAdministrador")

	if str := strings.TrimSpace(search); str != "" {
		like := "%" + strings.ToLower(str) + "%"
		q = q.Where("lower(nombre) LIKE ? OR lower(codigo) LIKE ?", like, like)
	}
	if a := strings.ToUpper(strings.TrimSpace(alcance)); a != "" {
		q = q.Where("alcance = ?", a)
	}
	if e := strings.ToUpper(strings.TrimSpace(estado)); e != "" {
		q = q.Where("estado = ?", e)
	}

	var rows []lealtad.Programa
	if err := q.Order("es_sistema DESC, CASE alcance WHEN 'GLOBAL' THEN 0 WHEN 'COALICION' THEN 1 ELSE 2 END, id ASC").Find(&rows).Error; err != nil {
		return nil, err
	}

	ids := make([]int32, 0, len(rows))
	for _, r := range rows {
		ids = append(ids, r.ID)
	}
	counts := make(map[int32]int64)
	if len(ids) > 0 {
		type cRow struct {
			ProgramaID int32
			Total      int64
		}
		var crows []cRow
		_ = s.db.WithContext(ctx).
			Table("lealtad_programa_empresas").
			Select("programa_id, COUNT(*) AS total").
			Where("programa_id IN ? AND activo = TRUE", ids).
			Group("programa_id").
			Scan(&crows).Error
		for _, c := range crows {
			counts[c.ProgramaID] = c.Total
		}
	}

	out := make([]lealtad.ProgramaResponse, 0, len(rows))
	for _, p := range rows {
		resp := lealtad.ProgramaResponse{
			ID:                     p.ID,
			Codigo:                 p.Codigo,
			Nombre:                 p.Nombre,
			Descripcion:            p.Descripcion,
			Alcance:                p.Alcance,
			EmpresaPropietariaID:   p.EmpresaPropietariaID,
			UsuarioAdministradorID: p.UsuarioAdministradorID,
			EsSistema:              p.EsSistema,
			MonedaReferenciaID:     p.MonedaReferenciaID,
			ValorPuntoRedencion:    p.ValorPuntoRedencion,
			DiasVencimiento:        p.DiasVencimiento,
			Estado:                 p.Estado,
			FechaInicio:            p.FechaInicio,
			FechaFin:               p.FechaFin,
			EmpresasAdheridasCount: counts[p.ID],
			PuedeEditar:            true,
			PuedeEliminar:          !p.EsSistema,
			PuedeVerEmpresas:       true,
			CreatedAt:              p.CreatedAt,
			UpdatedAt:              p.UpdatedAt,
		}
		if p.Moneda != nil {
			resp.MonedaCodigo = p.Moneda.CodigoISO
			resp.MonedaNombre = p.Moneda.NombreMoneda
			resp.MonedaSimbolo = p.Moneda.Simbolo
		}
		if p.EmpresaPropietaria != nil {
			if strings.TrimSpace(p.EmpresaPropietaria.RazonSocial) != "" {
				resp.EmpresaPropietariaNombre = p.EmpresaPropietaria.RazonSocial
			} else {
				resp.EmpresaPropietariaNombre = p.EmpresaPropietaria.NombreLegal
			}
		}
		if p.UsuarioAdministrador != nil {
			resp.UsuarioAdministradorUsername = p.UsuarioAdministrador.NombreUsuario
			resp.UsuarioAdministradorNombre = strings.TrimSpace(p.UsuarioAdministrador.Nombres + " " + p.UsuarioAdministrador.Apellidos)
		}
		out = append(out, resp)
	}
	return out, nil
}

func (s *Service) CrearPlanGlobal(ctx context.Context, claims *PlatformClaims, req lealtad.CrearProgramaRequest, ip string) (*lealtad.Programa, error) {
	codigo := strings.ToUpper(strings.TrimSpace(req.Codigo))
	nombre := strings.TrimSpace(req.Nombre)
	estado := strings.ToUpper(strings.TrimSpace(req.Estado))
	if estado == "" {
		estado = lealtad.EstadoActivo
	}
	fechaInicio := time.Now().UTC()
	if req.FechaInicio != nil {
		fechaInicio = req.FechaInicio.UTC()
	}
	if req.FechaFin != nil && req.FechaFin.UTC().Before(fechaInicio) {
		return nil, lealtad.ErrVigenciaInvalida
	}

	p := &lealtad.Programa{
		Codigo:              codigo,
		Nombre:              nombre,
		Descripcion:         trimPtr(req.Descripcion),
		Alcance:             lealtad.AlcanceGlobal,
		EsSistema:           false,
		MonedaReferenciaID:  req.MonedaReferenciaID,
		ValorPuntoRedencion: req.ValorPuntoRedencion,
		DiasVencimiento:     req.DiasVencimiento,
		Estado:              estado,
		FechaInicio:         fechaInicio,
		FechaFin:            req.FechaFin,
	}
	if err := s.db.WithContext(ctx).Create(p).Error; err != nil {
		if isUniqueErr(err) {
			return nil, lealtad.ErrCodigoDuplicado
		}
		return nil, err
	}
	pid64 := int64(p.ID)
	s.registrarAuditoria(ctx, s.db, claims.Sub, nil, "PLAN_LEALTAD_CREADO", "lealtad_programas", &pid64, map[string]any{
		"codigo": p.Codigo,
		"nombre": p.Nombre,
	}, ip)
	return p, nil
}

func (s *Service) ActualizarPlanSistema(ctx context.Context, claims *PlatformClaims, id int32, req lealtad.ActualizarProgramaRequest, ip string) (*lealtad.Programa, error) {
	var p lealtad.Programa
	if err := s.db.WithContext(ctx).Where("id = ?", id).First(&p).Error; err != nil {
		if errors.Is(err, gorm.ErrRecordNotFound) {
			return nil, lealtad.ErrProgramaNoEncontrado
		}
		return nil, err
	}

	updates := map[string]any{"updated_at": time.Now().UTC()}
	if req.Codigo != nil {
		cod := strings.ToUpper(strings.TrimSpace(*req.Codigo))
		if p.EsSistema && !strings.EqualFold(cod, p.Codigo) {
			return nil, lealtad.ErrPlanSistemaProtegido
		}
		if cod != "" {
			updates["codigo"] = cod
		}
	}
	if req.Nombre != nil && strings.TrimSpace(*req.Nombre) != "" {
		updates["nombre"] = strings.TrimSpace(*req.Nombre)
	}
	if req.Descripcion != nil {
		updates["descripcion"] = trimPtr(req.Descripcion)
	}
	if req.MonedaReferenciaID != nil {
		updates["moneda_referencia_id"] = *req.MonedaReferenciaID
	}
	if req.ValorPuntoRedencion != nil {
		updates["valor_punto_redencion"] = *req.ValorPuntoRedencion
	}
	if req.LimpiarDiasVencimiento {
		updates["dias_vencimiento"] = nil
	} else if req.DiasVencimiento != nil {
		updates["dias_vencimiento"] = *req.DiasVencimiento
	}
	if req.Estado != nil {
		updates["estado"] = strings.ToUpper(strings.TrimSpace(*req.Estado))
	}
	if req.FechaInicio != nil {
		updates["fecha_inicio"] = req.FechaInicio.UTC()
	}
	if req.LimpiarFechaFin {
		updates["fecha_fin"] = nil
	} else if req.FechaFin != nil {
		updates["fecha_fin"] = req.FechaFin.UTC()
	}

	if err := s.db.WithContext(ctx).Model(&lealtad.Programa{}).Where("id = ?", id).Updates(updates).Error; err != nil {
		if isUniqueErr(err) {
			return nil, lealtad.ErrCodigoDuplicado
		}
		return nil, err
	}
	pid64 := int64(id)
	s.registrarAuditoria(ctx, s.db, claims.Sub, nil, "PLAN_LEALTAD_ACTUALIZADO", "lealtad_programas", &pid64, updates, ip)

	var updated lealtad.Programa
	_ = s.db.WithContext(ctx).Preload("Moneda").Where("id = ?", id).First(&updated).Error
	return &updated, nil
}

func (s *Service) EliminarPlanSistema(ctx context.Context, claims *PlatformClaims, id int32, ip string) error {
	var p lealtad.Programa
	if err := s.db.WithContext(ctx).Where("id = ?", id).First(&p).Error; err != nil {
		if errors.Is(err, gorm.ErrRecordNotFound) {
			return lealtad.ErrProgramaNoEncontrado
		}
		return err
	}
	if p.EsSistema {
		return lealtad.ErrPlanSistemaProtegido
	}
	now := time.Now().UTC()
	if err := s.db.WithContext(ctx).Model(&lealtad.Programa{}).Where("id = ?", id).Updates(map[string]any{
		"estado":     lealtad.EstadoInactivo,
		"deleted_at": now,
		"updated_at": now,
	}).Error; err != nil {
		return err
	}
	pid64 := int64(id)
	s.registrarAuditoria(ctx, s.db, claims.Sub, nil, "PLAN_LEALTAD_ELIMINADO", "lealtad_programas", &pid64, map[string]any{"codigo": p.Codigo}, ip)
	return nil
}

func (s *Service) ListarReglasPlan(ctx context.Context, programaID int32) ([]lealtad.ReglaResponse, error) {
	var rows []lealtad.Regla
	if err := s.db.WithContext(ctx).
		Preload("Moneda").
		Preload("Empresa").
		Where("programa_id = ?", programaID).
		Order("CASE WHEN empresa_id IS NULL THEN 0 ELSE 1 END, prioridad ASC, id ASC").
		Find(&rows).Error; err != nil {
		return nil, err
	}
	out := make([]lealtad.ReglaResponse, 0, len(rows))
	for _, r := range rows {
		item := lealtad.ReglaResponse{
			ID:             r.ID,
			ProgramaID:     r.ProgramaID,
			EmpresaID:      r.EmpresaID,
			EsGlobal:       r.EmpresaID == nil,
			Nombre:         r.Nombre,
			TipoRegla:      r.TipoRegla,
			PuntosPorMonto: r.PuntosPorMonto,
			MontoBase:      r.MontoBase,
			CompraMinima:   r.CompraMinima,
			MonedaID:       r.MonedaID,
			Prioridad:      r.Prioridad,
			FechaInicio:    r.FechaInicio,
			FechaFin:       r.FechaFin,
			Activo:         r.Activo,
			PuedeEditar:    true,
			PuedeEliminar:  true,
			CreatedAt:      r.CreatedAt,
			UpdatedAt:      r.UpdatedAt,
		}
		if r.Moneda != nil {
			item.MonedaCodigo = r.Moneda.CodigoISO
			item.MonedaSimbolo = r.Moneda.Simbolo
		}
		if r.Empresa != nil {
			item.EmpresaNombre = r.Empresa.RazonSocial
		}
		out = append(out, item)
	}
	return out, nil
}

func (s *Service) CrearReglaGlobalPlan(ctx context.Context, claims *PlatformClaims, programaID int32, req lealtad.CrearReglaRequest, ip string) (*lealtad.Regla, error) {
	var p lealtad.Programa
	if err := s.db.WithContext(ctx).Where("id = ?", programaID).First(&p).Error; err != nil {
		if errors.Is(err, gorm.ErrRecordNotFound) {
			return nil, lealtad.ErrProgramaNoEncontrado
		}
		return nil, err
	}

	tipo := strings.ToUpper(strings.TrimSpace(req.TipoRegla))
	if tipo == "" {
		tipo = lealtad.TipoReglaPorMonto
	}
	montoBase := 1000.0
	if tipo != lealtad.TipoReglaPorMonto {
		montoBase = 1.0
	}
	if req.MontoBase != nil {
		montoBase = *req.MontoBase
	}
	compraMin := 0.0
	if req.CompraMinima != nil {
		compraMin = *req.CompraMinima
	}
	monedaID := p.MonedaReferenciaID
	if req.MonedaID != nil {
		monedaID = *req.MonedaID
	}
	prioridad := int32(100)
	if req.Prioridad != nil {
		prioridad = *req.Prioridad
	}
	fechaInicio := time.Now().UTC()
	if req.FechaInicio != nil {
		fechaInicio = req.FechaInicio.UTC()
	}
	activo := true
	if req.Activo != nil {
		activo = *req.Activo
	}

	r := &lealtad.Regla{
		ProgramaID:     programaID,
		EmpresaID:      nil,
		Nombre:         strings.TrimSpace(req.Nombre),
		TipoRegla:      tipo,
		PuntosPorMonto: req.PuntosPorMonto,
		MontoBase:      montoBase,
		CompraMinima:   compraMin,
		MonedaID:       monedaID,
		Prioridad:      prioridad,
		FechaInicio:    fechaInicio,
		FechaFin:       req.FechaFin,
		Activo:         activo,
	}
	if err := s.db.WithContext(ctx).Create(r).Error; err != nil {
		return nil, err
	}
	rid64 := int64(r.ID)
	s.registrarAuditoria(ctx, s.db, claims.Sub, nil, "REGLA_LEALTAD_CREADA", "lealtad_reglas", &rid64, map[string]any{
		"programa_id": programaID,
		"nombre":      r.Nombre,
	}, ip)
	return r, nil
}

func (s *Service) EliminarReglaPlan(ctx context.Context, claims *PlatformClaims, programaID, reglaID int32, ip string) error {
	now := time.Now().UTC()
	res := s.db.WithContext(ctx).Model(&lealtad.Regla{}).
		Where("id = ? AND programa_id = ? AND deleted_at IS NULL", reglaID, programaID).
		Updates(map[string]any{"activo": false, "deleted_at": now, "updated_at": now})
	if res.Error != nil {
		return res.Error
	}
	if res.RowsAffected == 0 {
		return lealtad.ErrReglaNoEncontrada
	}
	rid64 := int64(reglaID)
	s.registrarAuditoria(ctx, s.db, claims.Sub, nil, "REGLA_LEALTAD_ELIMINADA", "lealtad_reglas", &rid64, map[string]any{
		"programa_id": programaID,
	}, ip)
	return nil
}

func (s *Service) ObtenerConciliacionPlan(ctx context.Context, programaID int32, fechaDesde, fechaHasta string) (*lealtad.ConciliacionProgramaResponse, error) {
	var p lealtad.Programa
	if err := s.db.WithContext(ctx).Preload("Moneda").Where("id = ?", programaID).First(&p).Error; err != nil {
		if errors.Is(err, gorm.ErrRecordNotFound) {
			return nil, lealtad.ErrProgramaNoEncontrado
		}
		return nil, err
	}

	q := s.db.WithContext(ctx).
		Table("lealtad_transacciones lt").
		Select(`
			lt.empresa_id,
			COALESCE(NULLIF(trim(e.razon_social), ''), e.nombre_legal) AS empresa_nombre,
			e.identificador_fiscal AS empresa_nit,
			COALESCE(SUM(CASE WHEN lt.tipo_transaccion IN ('ACUMULACION', 'AJUSTE_POSITIVO') THEN lt.puntos ELSE 0 END), 0) AS puntos_emitidos,
			COALESCE(SUM(CASE WHEN lt.tipo_transaccion = 'REDENCION' THEN -lt.puntos ELSE 0 END), 0) AS puntos_redimidos,
			COALESCE(SUM(CASE WHEN lt.tipo_transaccion = 'REVERSO' THEN lt.puntos ELSE 0 END), 0) AS puntos_reversados,
			COALESCE(SUM(CASE WHEN lt.tipo_transaccion = 'VENCIMIENTO' THEN -lt.puntos ELSE 0 END), 0) AS puntos_vencidos,
			COUNT(*) AS total_transacciones
		`).
		Joins("JOIN empresas e ON e.id = lt.empresa_id").
		Where("lt.programa_id = ?", p.ID)

	if strings.TrimSpace(fechaDesde) != "" {
		if t, err := time.Parse("2006-01-02", strings.TrimSpace(fechaDesde)); err == nil {
			q = q.Where("lt.created_at >= ?", t.UTC())
		}
	}
	if strings.TrimSpace(fechaHasta) != "" {
		if t, err := time.Parse("2006-01-02", strings.TrimSpace(fechaHasta)); err == nil {
			q = q.Where("lt.created_at < ?", t.UTC().AddDate(0, 0, 1))
		}
	}

	var rows []lealtad.ConciliacionEmpresaItem
	if err := q.Group("lt.empresa_id, e.razon_social, e.nombre_legal, e.identificador_fiscal").
		Order("puntos_emitidos DESC, empresa_nombre ASC").
		Scan(&rows).Error; err != nil {
		return nil, err
	}

	resp := &lealtad.ConciliacionProgramaResponse{
		ProgramaID:          p.ID,
		ProgramaCodigo:      p.Codigo,
		ProgramaNombre:      p.Nombre,
		ValorPuntoRedencion: p.ValorPuntoRedencion,
		Empresas:            make([]lealtad.ConciliacionEmpresaItem, 0, len(rows)),
	}
	if p.Moneda != nil {
		resp.MonedaCodigo = p.Moneda.CodigoISO
		resp.MonedaSimbolo = p.Moneda.Simbolo
	}
	for _, r := range rows {
		r.BalanceNetoPuntos = r.PuntosEmitidos - r.PuntosRedimidos
		r.ValorNeto = math.Round(float64(r.BalanceNetoPuntos)*p.ValorPuntoRedencion*100) / 100
		resp.TotalEmitidos += r.PuntosEmitidos
		resp.TotalRedimidos += r.PuntosRedimidos
		resp.TotalVencidos += r.PuntosVencidos
		resp.Empresas = append(resp.Empresas, r)
	}
	return resp, nil
}

// =====================================================================
// Operadores de Plataforma y Auditoría
// =====================================================================

func (s *Service) ListarRolesPlataforma(ctx context.Context) ([]PlataformaRol, error) {
	var rows []PlataformaRol
	err := s.db.WithContext(ctx).Where("activo = TRUE").Order("id ASC").Find(&rows).Error
	return rows, err
}

func (s *Service) ListarOperadores(ctx context.Context) ([]OperadorDTO, error) {
	var rows []PlataformaUsuario
	if err := s.db.WithContext(ctx).Preload("Rol").Order("id ASC").Find(&rows).Error; err != nil {
		return nil, err
	}
	out := make([]OperadorDTO, 0, len(rows))
	for _, u := range rows {
		rolCod, rolNom := "", ""
		if u.Rol != nil {
			rolCod = u.Rol.Codigo
			rolNom = u.Rol.Nombre
		}
		out = append(out, OperadorDTO{
			ID:            u.ID,
			UUID:          u.UUID,
			RolID:         u.RolID,
			RolCodigo:     rolCod,
			RolNombre:     rolNom,
			NombreUsuario: u.NombreUsuario,
			Nombres:       u.Nombres,
			Apellidos:     u.Apellidos,
			Email:         u.Email,
			MFAHabilitado: u.MFAHabilitado,
			Activo:        u.Activo,
			UltimoLoginAt: u.UltimoLoginAt,
			CreatedAt:     u.CreatedAt,
		})
	}
	return out, nil
}

func (s *Service) CrearOperador(ctx context.Context, claims *PlatformClaims, req CrearOperadorRequest, ip string) (*OperadorDTO, error) {
	var rolCount int64
	_ = s.db.WithContext(ctx).Model(&PlataformaRol{}).Where("id = ? AND activo = TRUE", req.RolID).Count(&rolCount).Error
	if rolCount == 0 {
		return nil, ErrRolNoEncontrado
	}

	hash, err := bcrypt.GenerateFromPassword([]byte(req.Password), bcrypt.DefaultCost)
	if err != nil {
		return nil, err
	}
	createdBy := claims.Sub
	u := &PlataformaUsuario{
		RolID:         req.RolID,
		NombreUsuario: strings.TrimSpace(req.NombreUsuario),
		Nombres:       strings.TrimSpace(req.Nombres),
		Apellidos:     strings.TrimSpace(req.Apellidos),
		Email:         strings.ToLower(strings.TrimSpace(req.Email)),
		PasswordHash:  string(hash),
		Activo:        true,
		CreatedBy:     &createdBy,
	}
	if err := s.db.WithContext(ctx).Create(u).Error; err != nil {
		if isUniqueErr(err) {
			return nil, ErrOperadorDuplicado
		}
		return nil, err
	}

	uid := u.ID
	s.registrarAuditoria(ctx, s.db, claims.Sub, nil, "OPERADOR_CREADO", "plataforma_usuarios", &uid, map[string]any{
		"nombre_usuario": u.NombreUsuario,
		"email":          u.Email,
		"rol_id":         u.RolID,
	}, ip)

	var created PlataformaUsuario
	_ = s.db.WithContext(ctx).Preload("Rol").Where("id = ?", u.ID).First(&created).Error
	rolCod, rolNom := "", ""
	if created.Rol != nil {
		rolCod = created.Rol.Codigo
		rolNom = created.Rol.Nombre
	}
	return &OperadorDTO{
		ID:            created.ID,
		UUID:          created.UUID,
		RolID:         created.RolID,
		RolCodigo:     rolCod,
		RolNombre:     rolNom,
		NombreUsuario: created.NombreUsuario,
		Nombres:       created.Nombres,
		Apellidos:     created.Apellidos,
		Email:         created.Email,
		Activo:        created.Activo,
		CreatedAt:     created.CreatedAt,
	}, nil
}

func (s *Service) ActualizarOperador(ctx context.Context, claims *PlatformClaims, id int64, req ActualizarOperadorRequest, ip string) (*OperadorDTO, error) {
	if id == claims.Sub && req.Activo != nil && !*req.Activo {
		return nil, ErrAutoModificacion
	}
	updates := map[string]any{"updated_at": time.Now().UTC()}
	if req.RolID != nil {
		var rolCount int64
		_ = s.db.WithContext(ctx).Model(&PlataformaRol{}).Where("id = ? AND activo = TRUE", *req.RolID).Count(&rolCount).Error
		if rolCount == 0 {
			return nil, ErrRolNoEncontrado
		}
		updates["rol_id"] = *req.RolID
	}
	if req.NombreUsuario != nil {
		updates["nombre_usuario"] = strings.TrimSpace(*req.NombreUsuario)
	}
	if req.Nombres != nil {
		updates["nombres"] = strings.TrimSpace(*req.Nombres)
	}
	if req.Apellidos != nil {
		updates["apellidos"] = strings.TrimSpace(*req.Apellidos)
	}
	if req.Email != nil {
		updates["email"] = strings.ToLower(strings.TrimSpace(*req.Email))
	}
	if req.Password != nil && strings.TrimSpace(*req.Password) != "" {
		hash, err := bcrypt.GenerateFromPassword([]byte(*req.Password), bcrypt.DefaultCost)
		if err != nil {
			return nil, err
		}
		updates["password_hash"] = string(hash)
	}
	if req.Activo != nil {
		updates["activo"] = *req.Activo
	}

	res := s.db.WithContext(ctx).Model(&PlataformaUsuario{}).Where("id = ? AND deleted_at IS NULL", id).Updates(updates)
	if res.Error != nil {
		if isUniqueErr(res.Error) {
			return nil, ErrOperadorDuplicado
		}
		return nil, res.Error
	}
	if res.RowsAffected == 0 {
		return nil, ErrOperadorNoEncontrado
	}

	auditDetalle := map[string]any{}
	for k, v := range updates {
		if k != "password_hash" {
			auditDetalle[k] = v
		}
	}
	s.registrarAuditoria(ctx, s.db, claims.Sub, nil, "OPERADOR_ACTUALIZADO", "plataforma_usuarios", &id, auditDetalle, ip)

	var updated PlataformaUsuario
	_ = s.db.WithContext(ctx).Preload("Rol").Where("id = ?", id).First(&updated).Error
	rolCod, rolNom := "", ""
	if updated.Rol != nil {
		rolCod = updated.Rol.Codigo
		rolNom = updated.Rol.Nombre
	}
	return &OperadorDTO{
		ID:            updated.ID,
		UUID:          updated.UUID,
		RolID:         updated.RolID,
		RolCodigo:     rolCod,
		RolNombre:     rolNom,
		NombreUsuario: updated.NombreUsuario,
		Nombres:       updated.Nombres,
		Apellidos:     updated.Apellidos,
		Email:         updated.Email,
		Activo:        updated.Activo,
		UltimoLoginAt: updated.UltimoLoginAt,
		CreatedAt:     updated.CreatedAt,
	}, nil
}

func (s *Service) EliminarOperador(ctx context.Context, claims *PlatformClaims, id int64, ip string) error {
	if id == claims.Sub {
		return ErrAutoModificacion
	}
	now := time.Now().UTC()
	res := s.db.WithContext(ctx).Model(&PlataformaUsuario{}).
		Where("id = ? AND deleted_at IS NULL", id).
		Updates(map[string]any{"activo": false, "deleted_at": now, "updated_at": now})
	if res.Error != nil {
		return res.Error
	}
	if res.RowsAffected == 0 {
		return ErrOperadorNoEncontrado
	}
	s.registrarAuditoria(ctx, s.db, claims.Sub, nil, "OPERADOR_ELIMINADO", "plataforma_usuarios", &id, nil, ip)
	return nil
}

func (s *Service) ListarAuditoria(ctx context.Context, accion string, empresaID int32) ([]AuditoriaDTO, error) {
	q := s.db.WithContext(ctx).
		Table("plataforma_auditoria pa").
		Select(`
			pa.id, pa.plataforma_usuario_id,
			pu.nombre_usuario AS operador_username,
			trim(pu.nombres || ' ' || pu.apellidos) AS operador_nombre,
			pa.empresa_objetivo_id,
			COALESCE(NULLIF(trim(e.razon_social), ''), e.nombre_legal, '') AS empresa_objetivo_nombre,
			pa.accion, pa.entidad_tipo, pa.entidad_id,
			pa.detalle_json::text AS detalle_json,
			host(pa.ip_origen) AS ip_origen,
			pa.created_at
		`).
		Joins("JOIN plataforma_usuarios pu ON pu.id = pa.plataforma_usuario_id").
		Joins("LEFT JOIN empresas e ON e.id = pa.empresa_objetivo_id")

	if a := strings.TrimSpace(accion); a != "" {
		q = q.Where("upper(pa.accion) LIKE ?", "%"+strings.ToUpper(a)+"%")
	}
	if empresaID > 0 {
		q = q.Where("pa.empresa_objetivo_id = ?", empresaID)
	}

	var rows []AuditoriaDTO
	err := q.Order("pa.created_at DESC, pa.id DESC").Limit(100).Scan(&rows).Error
	if rows == nil {
		rows = []AuditoriaDTO{}
	}
	return rows, err
}

func trimPtr(p *string) *string {
	if p == nil {
		return nil
	}
	v := strings.TrimSpace(*p)
	if v == "" {
		return nil
	}
	return &v
}

func isUniqueErr(err error) bool {
	var pgErr *pgconn.PgError
	if errors.As(err, &pgErr) && pgErr.Code == "23505" {
		return true
	}
	return strings.Contains(strings.ToLower(err.Error()), "duplicate key")
}
