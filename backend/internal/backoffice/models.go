package backoffice

import (
	"time"

	"gorm.io/gorm"
)

// =====================================================================
// Modelos GORM del Control Plane y Módulos
// =====================================================================

type PlataformaRol struct {
	ID          int32     `gorm:"column:id;primaryKey;autoIncrement" json:"id"`
	Codigo      string    `gorm:"column:codigo;not null" json:"codigo"`
	Nombre      string    `gorm:"column:nombre;not null" json:"nombre"`
	Descripcion *string   `gorm:"column:descripcion" json:"descripcion,omitempty"`
	EsSistema   bool      `gorm:"column:es_sistema;not null" json:"es_sistema"`
	Activo      bool      `gorm:"column:activo;not null" json:"activo"`
	CreatedAt   time.Time `gorm:"column:created_at" json:"created_at"`
	UpdatedAt   time.Time `gorm:"column:updated_at" json:"updated_at"`
}

func (PlataformaRol) TableName() string { return "plataforma_roles" }

type PlataformaUsuario struct {
	ID            int64          `gorm:"column:id;primaryKey;autoIncrement"`
	UUID          string         `gorm:"column:uuid;default:gen_random_uuid()"`
	RolID         int32          `gorm:"column:rol_id;not null"`
	NombreUsuario string         `gorm:"column:nombre_usuario;not null"`
	Nombres       string         `gorm:"column:nombres;not null"`
	Apellidos     string         `gorm:"column:apellidos;not null"`
	Email         string         `gorm:"column:email;not null"`
	PasswordHash  string         `gorm:"column:password_hash;not null"`
	MFAHabilitado bool           `gorm:"column:mfa_habilitado;not null"`
	MFASecreto    *string        `gorm:"column:mfa_secreto"`
	Activo        bool           `gorm:"column:activo;not null"`
	UltimoLoginAt *time.Time     `gorm:"column:ultimo_login_at"`
	CreatedBy     *int64         `gorm:"column:created_by"`
	CreatedAt     time.Time      `gorm:"column:created_at;autoCreateTime"`
	UpdatedAt     time.Time      `gorm:"column:updated_at;autoUpdateTime"`
	DeletedAt     gorm.DeletedAt `gorm:"column:deleted_at"`

	Rol *PlataformaRol `gorm:"foreignKey:RolID;references:ID"`
}

func (PlataformaUsuario) TableName() string { return "plataforma_usuarios" }

type PlataformaAuditoria struct {
	ID                  int64     `gorm:"column:id;primaryKey;autoIncrement"`
	PlataformaUsuarioID int64     `gorm:"column:plataforma_usuario_id;not null"`
	EmpresaObjetivoID   *int32    `gorm:"column:empresa_objetivo_id"`
	Accion              string    `gorm:"column:accion;not null"`
	EntidadTipo         string    `gorm:"column:entidad_tipo;not null"`
	EntidadID           *int64    `gorm:"column:entidad_id"`
	DetalleJSON         string    `gorm:"column:detalle_json;type:jsonb;not null"`
	IPOrigen            *string   `gorm:"column:ip_origen"`
	CreatedAt           time.Time `gorm:"column:created_at;autoCreateTime"`
}

func (PlataformaAuditoria) TableName() string { return "plataforma_auditoria" }

type Modulo struct {
	ID          int32     `gorm:"column:id;primaryKey;autoIncrement" json:"id"`
	Codigo      string    `gorm:"column:codigo;not null" json:"codigo"`
	Nombre      string    `gorm:"column:nombre;not null" json:"nombre"`
	Descripcion *string   `gorm:"column:descripcion" json:"descripcion,omitempty"`
	Orden       int32     `gorm:"column:orden;not null" json:"orden"`
	Activo      bool      `gorm:"column:activo;not null" json:"activo"`
}

func (Modulo) TableName() string { return "modulos" }

type ModuloEmpresa struct {
	ID                    int64      `gorm:"column:id;primaryKey;autoIncrement"`
	EmpresaID             int32      `gorm:"column:empresa_id;not null"`
	ModuloID              int32      `gorm:"column:modulo_id;not null"`
	Activo                bool       `gorm:"column:activo;not null"`
	FechaActivacion       time.Time  `gorm:"column:fecha_activacion;not null"`
	FechaDesactivacion    *time.Time `gorm:"column:fecha_desactivacion"`
	UpdatedByPlataformaID *int64     `gorm:"column:updated_by_plataforma_id"`
	CreatedAt             time.Time  `gorm:"column:created_at;autoCreateTime"`
	UpdatedAt             time.Time  `gorm:"column:updated_at;autoUpdateTime"`
}

func (ModuloEmpresa) TableName() string { return "modulo_empresa" }

// =====================================================================
// DTOs de Autenticación, Resumen, Empresas, Módulos, Operadores y Auditoría
// =====================================================================

type LoginRequest struct {
	Identificador string `json:"identificador" binding:"required,min=1,max=255"`
	Password      string `json:"password"      binding:"required,min=1,max=72"`
}

type OperadorDTO struct {
	ID            int64      `json:"id"`
	UUID          string     `json:"uuid"`
	RolID         int32      `json:"rol_id"`
	RolCodigo     string     `json:"rol_codigo"`
	RolNombre     string     `json:"rol_nombre"`
	Permisos      []string   `json:"permisos,omitempty"`
	NombreUsuario string     `json:"nombre_usuario"`
	Nombres       string     `json:"nombres"`
	Apellidos     string     `json:"apellidos"`
	Email         string     `json:"email"`
	MFAHabilitado bool       `json:"mfa_habilitado"`
	Activo        bool       `json:"activo"`
	UltimoLoginAt *time.Time `json:"ultimo_login_at,omitempty"`
	CreatedAt     time.Time  `json:"created_at"`
}

type LoginResponse struct {
	AccessToken string      `json:"access_token"`
	TokenType   string      `json:"token_type"`
	ExpiresIn   int64       `json:"expires_in"`
	Operador    OperadorDTO `json:"operador"`
}

type ResumenPlataformaResponse struct {
	TotalEmpresas        int64 `json:"total_empresas"`
	EmpresasActivas      int64 `json:"empresas_activas"`
	TotalUsuariosCliente int64 `json:"total_usuarios_cliente"`
	TotalPlanesLealtad   int64 `json:"total_planes_lealtad"`
	OperadoresActivos    int64 `json:"operadores_activos"`
}

type ModuloEmpresaResumenDTO struct {
	ModuloID int32  `json:"modulo_id"`
	Codigo   string `json:"codigo"`
	Nombre   string `json:"nombre"`
	Activo   bool   `json:"activo"`
}

type EmpresaBackofficeDTO struct {
	ID                  int32                     `json:"id"`
	NombreLegal         string                    `json:"nombre_legal"`
	RazonSocial         string                    `json:"razon_social"`
	IdentificadorFiscal string                    `json:"identificador_fiscal"`
	Email               *string                   `json:"email,omitempty"`
	Direccion           *string                   `json:"direccion,omitempty"`
	Activo              bool                      `json:"activo"`
	TotalSucursales     int64                     `json:"total_sucursales"`
	TotalUsuarios       int64                     `json:"total_usuarios"`
	ModulosActivosCount int64                     `json:"modulos_activos_count"`
	Modulos             []ModuloEmpresaResumenDTO `json:"modulos" gorm:"-"`
	CreatedAt           time.Time                 `json:"created_at"`
}

type AdminInicialInput struct {
	NombreUsuario string `json:"nombre_usuario" binding:"required,min=3,max=50"`
	Nombres       string `json:"nombres"        binding:"required,min=1,max=100"`
	Apellidos     string `json:"apellidos"      binding:"required,min=1,max=100"`
	Email         string `json:"email"          binding:"required,email,max=255"`
	Password      string `json:"password"       binding:"required,min=6,max=72"`
}

type CrearEmpresaOnboardingRequest struct {
	NombreLegal         string             `json:"nombre_legal"         binding:"required,min=2,max=150"`
	RazonSocial         string             `json:"razon_social"         binding:"required,min=2,max=150"`
	IdentificadorFiscal string             `json:"identificador_fiscal" binding:"required,min=3,max=50"`
	Email               *string            `json:"email"                binding:"omitnil,email,max=255"`
	Telefono            *string            `json:"telefono"             binding:"omitnil,max=50"`
	Direccion           *string            `json:"direccion"            binding:"omitnil,max=255"`
	NombreSucursal      *string            `json:"nombre_sucursal"      binding:"omitnil,max=100"`
	ModuloIDs           []int32            `json:"modulo_ids"`
	AdminInicial        *AdminInicialInput `json:"admin_inicial"`
}

type ActualizarEmpresaBackofficeRequest struct {
	NombreLegal         *string `json:"nombre_legal"         binding:"omitnil,min=2,max=150"`
	RazonSocial         *string `json:"razon_social"         binding:"omitnil,min=2,max=150"`
	IdentificadorFiscal *string `json:"identificador_fiscal" binding:"omitnil,min=3,max=50"`
	Email               *string `json:"email"                binding:"omitnil,max=255"`
	Telefono            *string `json:"telefono"             binding:"omitnil,max=50"`
	Direccion           *string `json:"direccion"            binding:"omitnil,max=255"`
	Activo              *bool   `json:"activo"`
}

type ModuloEmpresaDTO struct {
	ModuloID            int32      `json:"modulo_id"`
	Codigo              string     `json:"codigo"`
	Nombre              string     `json:"nombre"`
	Descripcion         *string    `json:"descripcion,omitempty"`
	Activo              bool       `json:"activo"`
	FechaActivacion     *time.Time `json:"fecha_activacion,omitempty"`
	FechaDesactivacion  *time.Time `json:"fecha_desactivacion,omitempty"`
}

type ActualizarModuloItem struct {
	ModuloID int32 `json:"modulo_id" binding:"required,gt=0"`
	Activo   bool  `json:"activo"`
}

type ActualizarModulosEmpresaRequest struct {
	Modulos []ActualizarModuloItem `json:"modulos" binding:"required,min=1,dive"`
}

type CrearOperadorRequest struct {
	RolID         int32  `json:"rol_id"         binding:"required,gt=0"`
	NombreUsuario string `json:"nombre_usuario" binding:"required,min=3,max=50"`
	Nombres       string `json:"nombres"        binding:"required,min=1,max=100"`
	Apellidos     string `json:"apellidos"      binding:"required,min=1,max=100"`
	Email         string `json:"email"          binding:"required,email,max=255"`
	Password      string `json:"password"       binding:"required,min=6,max=72"`
}

type ActualizarOperadorRequest struct {
	RolID         *int32  `json:"rol_id"         binding:"omitnil,gt=0"`
	NombreUsuario *string `json:"nombre_usuario" binding:"omitnil,min=3,max=50"`
	Nombres       *string `json:"nombres"        binding:"omitnil,min=1,max=100"`
	Apellidos     *string `json:"apellidos"      binding:"omitnil,min=1,max=100"`
	Email         *string `json:"email"          binding:"omitnil,email,max=255"`
	Password      *string `json:"password"       binding:"omitnil,min=6,max=72"`
	Activo        *bool   `json:"activo"`
}

type AuditoriaDTO struct {
	ID                   int64     `json:"id"`
	PlataformaUsuarioID  int64     `json:"plataforma_usuario_id"`
	OperadorUsername     string    `json:"operador_username"`
	OperadorNombre       string    `json:"operador_nombre"`
	EmpresaObjetivoID    *int32    `json:"empresa_objetivo_id,omitempty"`
	EmpresaObjetivoNombre string   `json:"empresa_objetivo_nombre,omitempty"`
	Accion               string    `json:"accion"`
	EntidadTipo          string    `json:"entidad_tipo"`
	EntidadID            *int64    `json:"entidad_id,omitempty"`
	DetalleJSON          string    `json:"detalle_json"`
	IPOrigen             *string   `json:"ip_origen,omitempty"`
	CreatedAt            time.Time `json:"created_at"`
}
