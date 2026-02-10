import json
import logging
from odoo.exceptions import ValidationError
import requests

_logger = logging.getLogger(__name__)

def build_common_headers():
    """Construye los headers comunes para las peticiones a la API."""
    return {
        'Content-Type': 'application/json'
    }

def log_request(url, params, body):
    """Log de la solicitud enviada a la API."""
    _logger.info("➡️ URL: %s", url)
    _logger.info("➡️ Parámetros:\n%s", json.dumps(params or {}, indent=2, ensure_ascii=False))
    _logger.info("➡️ JSON a enviar:\n%s", json.dumps(body or {}, indent=2, ensure_ascii=False))

def handle_api_response(response, body=None, params=None):
    """Maneja y valida la respuesta de la API."""
    # Imprimir la respuesta cruda de la API antes de procesarla
    _logger.info("✅ Respuesta cruda de la API:\n%s", response.text)

    try:
        # Intenta decodificar la respuesta JSON
        data = response.json()
    except ValueError:
        _logger.error("❌ No se pudo decodificar la respuesta JSON.")
        log_request(getattr(response, 'url', 'Desconocida'), params, body)
        raise ValidationError("La respuesta de la DGII no es un JSON válido.")

    if response.status_code != 200:
        mensaje = extract_error_message(data)
        log_request(getattr(response, 'url', 'Desconocida'), params, body)
        raise ValidationError(f"Error al consumir la API:\n{mensaje}")


    return data


def extract_error_message(response_data):
    """Extrae el mensaje de error del JSON de respuesta."""
    try:
        if isinstance(response_data, dict):
            if 'mensajes' in response_data and isinstance(response_data['mensajes'], list):
                return response_data['mensajes'][0].get('valor', 'Error desconocido')
            elif 'errors' in response_data:
                errores = response_data['errors']
                return "\n".join([f"{clave}: {', '.join(valores)}" for clave, valores in errores.items() if isinstance(valores, list)])
        return json.dumps(response_data, indent=2, ensure_ascii=False)
    except Exception as e:
        return f"Respuesta inesperada de la API: {str(e)}\n{json.dumps(response_data, indent=2, ensure_ascii=False)}"

# Ejemplo de uso de la función para realizar una solicitud API
def send_request(url, params, body):
    """Envía una solicitud POST a la API y maneja la respuesta."""
    try:
        response = requests.post(url, params=params, json=body, headers=build_common_headers(), timeout=30)
        return handle_api_response(response, body, params)
    except requests.exceptions.Timeout:
        raise ValidationError("La solicitud a la API ha superado el tiempo de espera.")
    except requests.exceptions.RequestException as e:
        _logger.error("Error en la conexión con la API: %s", e)
        raise ValidationError("Hubo un problema con la conexión a la API.")
