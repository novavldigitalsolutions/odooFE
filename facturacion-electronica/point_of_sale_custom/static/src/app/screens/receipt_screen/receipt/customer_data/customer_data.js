import { Component, useState } from "@odoo/owl";
import { usePos } from "@point_of_sale/app/store/pos_hook";
import { useService } from "@web/core/utils/hooks";

export class CustomerData extends Component {
    static template = "point_of_sale_custom.CustomerData";
    static props = {};
    
    setup() {
        this.pos = usePos();
        this.ui = useState(useService("ui"));
        
        // Obtener la orden actual
        const order = this.pos.get_order();
        
        // Obtener el partner (cliente) de forma segura
        const partner = order?.partner_id || order?.get_partner();
        
        // Asignar valores con validación
        this.customerName = partner?.name || "CONSUMIDOR FINAL";
        this.customerVat = partner?.vat || "N/A";
        this.customerPhone = partner?.phone || partner?.mobile || "N/A";
    }
}
