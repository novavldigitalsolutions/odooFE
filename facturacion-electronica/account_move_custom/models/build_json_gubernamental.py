from odoo.exceptions import ValidationError
from .utils_invoice import get_emisor, get_comprador, get_items, get_id_doc, get_exchange_rate
from odoo.fields import Date as fields_date

def build_json_gubernamental(invoice, ambiente):
    invoice.ensure_one()

    url = 'https://pymesecf.com/api/ECF/EnvioECF'
    headers = {
        "Content-Type": "application/json"
    }
    params = {
        "ambiente": ambiente
    }

    body = {
        "ECFEncabezado": {
            "IdDoc": get_id_doc(invoice),
            "Emisor": get_emisor(invoice),
            "Comprador": get_comprador(invoice),
        },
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

    # Si la moneda no es DOP, incluir la sección de "OtraMoneda"
    if invoice.currency_id.name.upper() != 'DOP':
        tipo_cambio = get_exchange_rate(invoice.currency_id, invoice.company_id, invoice.invoice_date)
        body["ECFEncabezado"]["OtraMoneda"] = {
            "TipoMoneda": invoice.currency_id.name,  # Moneda en la que se realiza la transacción
            "MontoTotalOtraMoneda": f"{invoice.amount_total_signed:.2f}",  # Monto total en moneda extranjera
            "TipoCambio": f"{tipo_cambio:.2f}"  # Tipo de cambio con 2 decimales
        }

    return url, headers, params, body
