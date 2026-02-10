from .utils_invoice import get_emisor, get_comprador, get_items, get_id_doc, get_exchange_rate

def build_json_exportacion(invoice, ambiente):
    invoice.ensure_one()

    # Validaciones
    if not invoice.partner_id.country_id:
        raise ValidationError(f"El cliente '{invoice.partner_id.name}' no tiene país configurado (requerido para exportaciones).")

    if not invoice.currency_id or invoice.currency_id.name == 'DOP':
        raise ValidationError("Las facturas de tipo 46 deben estar emitidas en moneda extranjera (distinta de DOP).")

    url = 'https://pymesecf.com/api/ECF/EnvioECF'
    headers = {
        "Content-Type": "application/json"
    }
    params = {
        "ambiente": ambiente
    }

    # Construcción del cuerpo del JSON
    body = {
        "ECFEncabezado": {
            "IdDoc": get_id_doc(invoice),
            "Emisor": get_emisor(invoice),
            "Comprador": get_comprador(invoice),
            "OtraMoneda": {
                "TipoMoneda": invoice.currency_id.name,  # Moneda extranjera
                "MontoTotalOtraMoneda": f"{invoice.amount_total_signed:.2f}",
                "TipoCambio": f"{get_exchange_rate(invoice.currency_id, invoice.company_id, invoice.invoice_date or fields.Date.today()):.2f}"
            }
        },
        "DetallesItems": {
            "Item": get_items(invoice.invoice_line_ids)  # Detalles de los ítems de la factura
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
