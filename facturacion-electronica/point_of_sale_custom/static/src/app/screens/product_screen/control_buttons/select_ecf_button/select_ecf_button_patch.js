/** @odoo-module **/

import { patch } from "@web/core/utils/patch";
import { ControlButtons } from "@point_of_sale/app/screens/product_screen/control_buttons/control_buttons";
import { SelectEcfButton } from "./select_ecf_button";

console.log("⚙️ Cargando patch SelectEcfButton en ControlButtons");

patch(ControlButtons, {
    components: {
        ...ControlButtons.components,
        SelectEcfButton,
    },
});
