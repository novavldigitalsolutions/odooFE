from odoo.exceptions import ValidationError
from .utils_invoice import get_emisor, get_comprador, get_items, get_id_doc, get_exchange_rate

def build_json_pago_exterior(invoice, ambiente):
    invoice.ensure_one()

    # Validar que el cliente tenga país configurado
    if not invoice.partner_id.country_id:
        raise ValidationError(f"El cliente '{invoice.partner_id.name}' no tiene país configurado (requerido para Pago al Exterior).")

    # Validar que la factura esté en moneda extranjera (no DOP)
    if not invoice.currency_id or invoice.currency_id.name == 'DOP':
        raise ValidationError("Las facturas de tipo 47 deben estar emitidas en moneda extranjera (distinta de DOP).")

    url = 'https://pymesecf.com/api/ECF/EnvioECF'
    headers = {
        "Content-Type": "application/json"
    }
    params = {
        "ambiente": ambiente
    }

    # Obtener la tasa de cambio para la moneda extranjera
    tipo_cambio = get_exchange_rate(invoice.currency_id, invoice.company_id, invoice.invoice_date)

    # Construcción del cuerpo del JSON con la estructura correcta
    body = {
        "ECFEncabezado": {
            "IdDoc": get_id_doc(invoice),
            "Emisor": get_emisor(invoice),
            "Comprador": {
                "IdentificadorExtranjero": invoice.partner_id.vat or "",  # Reemplazo de RNCComprador por IdentificadorExtranjero
                "RazonSocialComprador": invoice.partner_id.name  # Ahora se usa RazonSocialComprador
            },
            "OtraMoneda": {
                "TipoMoneda": invoice.currency_id.name,  # Moneda en la que se realiza la transacción
                "MontoTotalOtraMoneda": f"{invoice.amount_total_signed:.2f}",  # Monto total en moneda extranjera
                "TipoCambio": f"{tipo_cambio:.2f}"  # Tipo de cambio con 2 decimales
            }
        },
        "DetallesItems": {
            "Item": []
        }
    }

    # Agregar los ítems con los detalles correspondientes
    line_number = 1
    for line in invoice.invoice_line_ids:
        item_data = {
            "NumeroLinea": str(line_number),
            "IndicadorFacturacion": "4",  # Indicador de facturación para este tipo de documento
            "NombreItem": line.product_id.name,
            "IndicadorBienoServicio": "2" if line.product_id.type == 'service' else "1",  # 2 para servicio, 1 para bien
            "CantidadItem": f"{line.quantity:.2f}",
            "UnidadMedida": str(line.product_uom_id.x_studio_codigo_dgii or '43'),  # Código de unidad de medida
            "PrecioUnitarioItem": f"{line.price_unit:.2f}",
            "MontoItem": f"{round(line.price_unit * line.quantity, 2):.2f}",
        }

        # Incluir retención si es necesario
        item_data["retencion"] = {
            "indicadorAgenteRetencionoPercepcion": "2",  # Ejemplo de valor, ajusta según lo que sea necesario
            "montoISRRetenido": f"{round(line.price_unit * 0.25, 2)}"  # Ejemplo de retención, ajusta según sea necesario
        }

        # Si hay una moneda extranjera, agregar detalles
        if line.move_id.currency_id.name != 'DOP':
            item_data['OtraMonedaDetalle'] = {
                'PrecioOtraMoneda': f"{line.price_unit:.2f}",
                'MontoItemOtraMoneda': f"{round(line.price_unit * line.quantity, 2):.2f}",
                'TipoMoneda': line.move_id.currency_id.name.upper()
            }

        body["DetallesItems"]["Item"].append(item_data)
        line_number += 1

    # Datos adicionales
    body["DatosAdicionales"] = {
        "CorreoResponsable": invoice.company_id.email or "",
        "SecuencialERP": invoice.name,
        "UsuarioTransaccionERP": invoice.user_id.name or "",
        "IP": "127.0.0.1",
        "NombreIntegracion": "Odoo v17"
    }

    return url, headers, params, body
