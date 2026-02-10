from .utils_invoice import get_emisor, get_comprador, get_items, get_id_doc, get_exchange_rate

def build_json_regimen_especial(invoice, ambiente):
    invoice.ensure_one()

    url = 'https://pymesecf.com/api/ECF/EnvioECF'
    headers = {
        "Content-Type": "application/json"
    }
    params = {
        "ambiente": ambiente
    }

    # Construcción del cuerpo JSON según el formato requerido
    body = {
        "ECFEncabezado": {
            "IdDoc": {
                "TipoeCF": "44",  # Tipo de ECF para Régimen Especial
                "IndicadorMontoGravado": "0",  # Tipo de gravamen
                "TipoIngresos": "01",  # Tipo de ingreso (por ejemplo, operaciones no financieras)
                "TipoPago": "1"  # Tipo de pago (por ejemplo, contado)
            },
            "Emisor": get_emisor(invoice),
            "Comprador": get_comprador(invoice)
        },
        "DetallesItems": {
            "Item": get_items(invoice.invoice_line_ids)  # Utiliza la función get_items para obtener los ítems
        }
    }

    # Si la factura tiene una moneda diferente a DOP, se agrega la sección "OtraMoneda"
    if invoice.currency_id.name != 'DOP':
        tipo_cambio = get_exchange_rate(invoice.currency_id, invoice.company_id, invoice.invoice_date)
        body["ECFEncabezado"]["OtraMoneda"] = {
            "TipoMoneda": invoice.currency_id.name,
            "MontoTotalOtraMoneda": f"{invoice.amount_total_signed:.2f}",
            "TipoCambio": f"{tipo_cambio:.2f}"
        }

    return url, headers, params, body
