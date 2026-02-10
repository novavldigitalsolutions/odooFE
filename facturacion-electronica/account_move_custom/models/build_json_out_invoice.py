# build_json_out_invoice.py

from .api_utils import build_common_headers
from .utils_invoice import get_id_doc, get_emisor, get_comprador, get_items, get_exchange_rate
from odoo.exceptions import ValidationError
from odoo.fields import Date as fields_date

def build_json_out_invoice(invoice, ambiente):
    invoice.ensure_one()

    if not invoice.out_invoice_ecf_type:
        raise ValidationError("El campo 'Tipo de ECF' es requerido.")
    if not invoice.out_invoice_income_type:
        raise ValidationError("El campo 'Tipo de ingreso' es requerido.")
    if not invoice.out_invoice_payment_type:
        raise ValidationError("El campo 'Tipo de Pago' es requerido.")

    ecf_encabezado = {
        'IdDoc': get_id_doc(invoice),
        'Emisor': get_emisor(invoice),
        'Comprador': get_comprador(invoice)
    }

    # Si aplica moneda extranjera
    if invoice.currency_id and invoice.currency_id.name.upper() != 'DOP':
        tipo_cambio = get_exchange_rate(
            invoice.currency_id,
            invoice.company_id,
            invoice.invoice_date or fields_date.today()
        )
        ecf_encabezado['OtraMoneda'] = {
            'TipoMoneda': invoice.currency_id.name.upper(),
            'MontoTotalOtraMoneda': f"{invoice.amount_total:.2f}",
            'TipoCambio': f"{tipo_cambio:.2f}"
        }

    # Determinar URL según si es un resumen
    if invoice.out_invoice_ecf_type == '32' and invoice.amount_total < 250000:
        url = 'https://pymesecf.com/api/ECF/EnvioResumen'
        params = {'Ambiente': ambiente, 'ticket': 'false'}
    else:
        url = 'https://pymesecf.com/api/ECF/EnvioECF'
        params = {'Ambiente': ambiente}

    body = {
        'ECFEncabezado': ecf_encabezado,
        'DetallesItems': {'Item': get_items(invoice.invoice_line_ids)},
        'DatosAdicionales': {
            "CorreoResponsable": invoice.company_id.email or "",
            "SecuencialERP": invoice.name,
            "UsuarioTransaccionERP": invoice.user_id.name or "",
            "IP": "127.0.0.1",
            "NombreIntegracion": "Odoo v17"
        }
    }

    return url, build_common_headers(), params, body
