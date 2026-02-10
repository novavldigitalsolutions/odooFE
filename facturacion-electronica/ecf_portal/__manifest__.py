{
    'name': 'Portal ECF',
    'version': '19.0.1.0.0',
    'license': 'LGPL-3',
    'depends': ['base'],
    'category': 'Accounting',
    'summary': 'Portal ECF integrado mediante iframe',
    'description': "Agrega un menú 'Portal ECF' que muestra el portal ECF dentro de Odoo en un iframe.",
    'installable': True,
    'application': True,
    'data': [
        'security/ir.model.access.csv',
        'views/ecf_portal_view.xml',
        'views/ecf_portal_menu.xml',
    ],
    'assets': {
        'web.assets_backend': [
            # Aquí puedes añadir archivos JS/CSS si los necesitas
        ],
    },
}
