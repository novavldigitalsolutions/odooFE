from odoo.exceptions import ValidationError
from odoo.fields import Date as fields_date
from .api_utils import build_common_headers
from .utils_invoice import get_id_doc, get_emisor, get_comprador, get_items, get_exchange_rate

def build_json_refund(invoice, ambiente):
    invoice.ensure_one()

    if not invoice.reversed_entry_id:
        raise ValidationError(f"La nota de crédito {invoice.name} no tiene factura asociada")

    if not invoice.out_refund_modification_code:
        raise ValidationError("El campo 'Código de Modificación' es requerido")

    if not invoice.out_invoice_e_ncf:
        raise ValidationError("No se encontró el NCF modificado para la nota de crédito.")

    if not invoice.out_invoice_digital_signature_date:
        raise ValidationError("La fecha de firma del NCF modificado no está disponible.")

    url = 'https://pymesecf.com/api/ECF/EnvioECF'
    params = {"ambiente": ambiente}
    headers = build_common_headers()

    # Construcción inicial del encabezado
    ecf_encabezado = {
        "IdDoc": get_id_doc(invoice),
        "Emisor": get_emisor(invoice),
        "Comprador": get_comprador(invoice)
    }

    # Agregar información de moneda extranjera si aplica
    if invoice.currency_id and invoice.currency_id.name.upper() != 'DOP':
        tipo_cambio = get_exchange_rate(
            invoice.currency_id,
            invoice.company_id,
            invoice.invoice_date or fields_date.today()
        )
        ecf_encabezado["OtraMoneda"] = {
            "TipoMoneda": invoice.currency_id.name.upper(),
            "MontoTotalOtraMoneda": f"{invoice.amount_total:.2f}",
            "TipoCambio": f"{tipo_cambio:.2f}"
        }

    # Construcción del cuerpo completo
    body = {
        "ECFEncabezado": ecf_encabezado,
        "DetallesItems": {
            "Item": get_items(invoice.invoice_line_ids)
        },
        "informacionReferencia": {
            "ncfModificado": invoice.out_invoice_e_ncf,
            "fechaNCFModificado": invoice.out_invoice_digital_signature_date.strftime('%d-%m-%Y'),
            "codigoModificacion": invoice.out_refund_modification_code,
            "razonModificacion": invoice.ref.split(', ')[1] if invoice.ref and ', ' in invoice.ref else 'Razón no especificada'
        },
        "DatosAdicionales": {
            "CorreoResponsable": invoice.company_id.email or "",
            "SecuencialERP": invoice.name,
            "UsuarioTransaccionERP": invoice.user_id.name or "",
            "IP": "127.0.0.1",
            "NombreIntegracion": "Odoo v17"
        }
    }

    return url, headers, params, body
