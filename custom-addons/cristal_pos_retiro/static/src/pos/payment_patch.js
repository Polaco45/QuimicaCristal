/** @odoo-module */

import { toRaw } from "@odoo/owl";
import { patch } from "@web/core/utils/patch";
import { PaymentScreen } from "@point_of_sale/app/screens/payment_screen/payment_screen";
import { PosOrder } from "@point_of_sale/app/models/pos_order";
import { makeAwaitable } from "@point_of_sale/app/store/make_awaitable_dialog";
import { CristalRetiroDialog } from "./retiro_dialog";

// ¿El ticket se cobra (en todo o en parte) a "Cuenta de cliente"? Solo ventas, no devoluciones.
function needsRetiro(order) {
    if (!order || !order.get_partner() || order.get_total_with_tax() <= 0) {
        return false;
    }
    return order.payment_ids.some(
        (p) => p.payment_method_id?.type === "pay_later" && p.get_amount() > 0
    );
}

patch(PaymentScreen.prototype, {
    async validateOrder(isForceValidate) {
        const order = this.currentOrder;
        if (needsRetiro(order) && !order.uiState.cristalRetiroOk) {
            const res = await makeAwaitable(this.dialog, CristalRetiroDialog, { order });
            if (!res?.ok) {
                return;
            }
        }
        return await super.validateOrder(...arguments);
    },
});

patch(PosOrder.prototype, {
    getCustomerDisplayData() {
        const data = super.getCustomerDisplayData(...arguments);
        data.cristalRetiro = toRaw(this.uiState?.cristalRetiroDisplay) || null;
        return data;
    },
    export_for_printing() {
        const data = super.export_for_printing(...arguments);
        if (this.cristal_retiro_name) {
            data.cristal_retiro = {
                name: this.cristal_retiro_name,
                dni: this.cristal_retiro_dni || "",
                signed: !!this.uiState?.cristalRetiroSigned,
            };
        }
        return data;
    },
});
