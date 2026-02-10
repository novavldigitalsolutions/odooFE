{
    'name': 'Modulo de Facturacion Electronica RD - Qudif',
    'version': '18.0.0.0.0',
    'license': 'LGPL-3',
    'depends': ['account', 'product'],
    'category': 'Accounting',
    'summary': 'Modulo de facturas electronicas',
    'installable': True,
    'application': False,
    'data': [
        'security/ir.model.access.csv',

        'views/account_move_custom_views.xml',
        'views/product_template_custom_views.xml',
        'views/templates.xml',

        'reports/account_move_custom_report.xml',

        'wizard/account_payment_register_view.xml',
    ],
}
