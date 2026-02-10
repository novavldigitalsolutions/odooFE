from odoo.exceptions import ValidationError
from .api_utils import build_common_headers
from .utils_invoice import get_id_doc, get_emisor, get_comprador, get_items, get_exchange_rate
import logging

_logger = logging.getLogger(__name__)

def build_json_purchase_invoice(invoice, ambiente):
    invoice.ensure_one()

    url = 'https://pymesecf.com/api/ECF/EnvioECF'
    headers = build_common_headers()
    params = {'ambiente': ambiente}

    # Caso 1: Basado en hoja de gasto
    if invoice.expense_sheet_id:
        if not invoice.purchase_invoice_ecf_type:
            raise ValidationError("El campo 'Tipo de ECF' es requerido para hoja de gasto.")
        if invoice.purchase_invoice_ecf_type == '47' and not invoice.expense_retention_perception_indicator:
            raise ValidationError("Debe especificar el 'Indicador Agente Retención Percepción' para tipo 47.")
        return url, headers, params, _build_body(invoice)

    # Caso 2: Basado en orden de compra
    purchase_order = invoice.env['purchase.order'].search([('invoice_ids', 'in', [invoice.id])], limit=1)
    if purchase_order:
        if not invoice.purchase_invoice_ecf_type:
            raise ValidationError("El campo 'Tipo de ECF' es requerido para orden de compra.")
        if invoice.purchase_invoice_ecf_type == '41':
            if not invoice.purchase_order_retention_perception_indicator:
                raise ValidationError("Debe especificar el 'Indicador Agente Retención Percepción' para tipo 41.")
            if not invoice.purchase_order_payment_type:
                raise ValidationError("El campo 'Tipo de Pago' es requerido para tipo 41.")

        if invoice.purchase_order_e_ncf:
            return None, None, None, None  # Ya fue emitida

        return url, headers, params, _build_body(invoice, include_comprador=True)

    # Caso 3: Sin hoja de gasto ni orden de compra
    _logger.warning(f"⚠️ Factura {invoice.name} no está vinculada ni a hoja de gasto ni a orden de compra. Se procesará como gasto menor.")
    if not invoice.purchase_invoice_ecf_type:
        raise ValidationError("Debe seleccionar el 'Tipo de ECF (Compra)' para procesar la factura.")
    return url, headers, params, _build_body(invoice)

def _build_body(invoice, include_comprador=False):
    tipo_ecf = invoice.purchase_invoice_ecf_type

    # Construcción del encabezado
    encabezado = {
        "IdDoc": get_id_doc(invoice),
        "Emisor": get_emisor(invoice)
    }

    # Incluir Comprador si se solicita explícitamente o si el tipo de ECF lo requiere (como el 41)
    if include_comprador or tipo_ecf == '41':
        comprador_data = get_comprador(invoice)
        if comprador_data:
            encabezado["Comprador"] = comprador_data

    # Construcción del cuerpo completo
    body = {
        "ECFEncabezado": encabezado,
        "DetallesItems": {
            "Item": get_items(invoice.invoice_line_ids)
        },
        "DatosAdicionales": {
            "CorreoResponsable": invoice.company_id.email or "",
            "SecuencialERP": invoice.name,
            "UsuarioTransaccionERP": invoice.user_id.name or "",
            "IP": "127.0.0.1",
            "NombreIntegracion": "Odoo v17"
        }
    }

    if invoice.currency_id.name != 'DOP':
        tipo_cambio = get_exchange_rate(invoice.currency_id, invoice.company_id, invoice.invoice_date)
        body["OtraMoneda"] = {
            "TipoMoneda": invoice.currency_id.name,
            "MontoTotalOtraMoneda": f"{invoice.amount_total_signed:.2f}",
            "TipoCambio": f"{tipo_cambio:.2f}"
        }

    return body
