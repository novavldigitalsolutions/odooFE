odoo.define('point_of_sale_custom.patch_product_screen', function (require) {
    'use strict';

    const { patch } = require('@web/core/utils/patch');
    const ProductScreen = require('point_of_sale.ProductScreen');
    const SelectEcfButton = require('point_of_sale_custom.SelectEcfButton');

    patch(ProductScreen, {
        components: {
            ...ProductScreen.components,
            SelectEcfButton,
        },
    });
});
