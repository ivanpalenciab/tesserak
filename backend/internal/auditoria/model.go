package auditoria

import (
	"encoding/json"
	"time"
)

const (
	OrigenPlataformaWeb      = "PLATAFORMA_WEB"
	OrigenAPIExterna         = "API_EXTERNA"
	OrigenWebhookShopify     = "WEBHOOK_SHOPIFY"
	OrigenWebhookWooCommerce = "WEBHOOK_WOOCOMMERCE"
	OrigenSistema            = "SISTEMA"
)

type AuditoriaEvento struct {
	ID                int64           `gorm:"column:id;primaryKey;autoIncrement" json:"id"`
	EmpresaID         *int32          `gorm:"column:empresa_id" json:"empresa_id"`
	SucursalID        *int32          `gorm:"column:sucursal_id" json:"sucursal_id"`
	UsuarioID         *int64          `gorm:"column:usuario_id" json:"usuario_id"`
	Origen            string          `gorm:"column:origen;not null" json:"origen"`
	CanalDetalle      *string         `gorm:"column:canal_detalle" json:"canal_detalle"`
	Accion            string          `gorm:"column:accion;not null" json:"accion"`
	EntidadTipo       string          `gorm:"column:entidad_tipo;not null" json:"entidad_tipo"`
	EntidadID         *int64          `gorm:"column:entidad_id" json:"entidad_id"`
	ReferenciaExterna *string         `gorm:"column:referencia_externa" json:"referencia_externa"`
	IdempotencyKey    *string         `gorm:"column:idempotency_key" json:"idempotency_key"`
	RequestID         string          `gorm:"column:request_id;not null" json:"request_id"`
	MetodoHTTP        string          `gorm:"column:metodo_http;not null" json:"metodo_http"`
	Ruta              string          `gorm:"column:ruta;not null" json:"ruta"`
	StatusCode        int16           `gorm:"column:status_code;not null" json:"status_code"`
	Exitoso           bool            `gorm:"column:exitoso;not null" json:"exitoso"`
	ErrorCode         *string         `gorm:"column:error_code" json:"error_code"`
	DuracionMs        int32           `gorm:"column:duracion_ms;not null" json:"duracion_ms"`
	IPOrigen          *string         `gorm:"column:ip_origen" json:"ip_origen"`
	UserAgent         *string         `gorm:"column:user_agent" json:"user_agent"`
	DetalleJSON       json.RawMessage `gorm:"column:detalle_json;type:jsonb;not null" json:"detalle_json"`
	CreatedAt         time.Time       `gorm:"column:created_at;autoCreateTime" json:"created_at"`
}

func (AuditoriaEvento) TableName() string { return "auditoria_eventos" }
