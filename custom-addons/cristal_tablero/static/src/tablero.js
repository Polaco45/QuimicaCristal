/** @odoo-module **/
// Tablero de ganancia: pide el estado de resultados del mes al servidor y lo dibuja.
// Se refresca solo cada 5 minutos mientras la pantalla está abierta.
import { registry } from "@web/core/registry";
import { Component, onWillStart, onWillUnmount, useState } from "@odoo/owl";
import { useService } from "@web/core/utils/hooks";

const REFRESH_MS = 5 * 60 * 1000;

export class CristalTablero extends Component {
    static template = "cristal_tablero.Tablero";
    static props = ["*"];

    setup() {
        this.orm = useService("orm");
        this.action = useService("action");
        this.state = useState({
            data: null,
            month: null,
            companyId: null,
            loading: true,
            error: null,
            updatedAt: "",
        });
        onWillStart(() => this.load());
        this.timer = setInterval(() => this.load(), REFRESH_MS);
        onWillUnmount(() => clearInterval(this.timer));
    }

    async load() {
        this.state.loading = true;
        try {
            const data = await this.orm.call("cristal.tablero", "get_data", [], {
                month: this.state.month,
                company_id: this.state.companyId,
            });
            this.state.data = data;
            this.state.month = data.month;
            this.state.companyId = data.company_id;
            this.state.error = null;
            this.state.updatedAt = new Date().toLocaleTimeString("es-AR", {
                hour: "2-digit",
                minute: "2-digit",
            });
        } catch (e) {
            this.state.error =
                (e && e.data && e.data.message) || (e && e.message) || "No se pudo cargar el tablero.";
        }
        this.state.loading = false;
    }

    goMonth(month) {
        if (!month) {
            return;
        }
        this.state.month = month;
        this.load();
    }

    onCompanyChange(ev) {
        this.state.companyId = parseInt(ev.target.value, 10);
        this.load();
    }

    money(value) {
        const symbol = (this.state.data && this.state.data.currency_symbol) || "$";
        const n = Math.round(value || 0);
        const txt = Math.abs(n).toLocaleString("es-AR", { maximumFractionDigits: 0 });
        return (n < 0 ? "-" : "") + symbol + " " + txt;
    }

    usd(value) {
        const n = Math.round(value || 0);
        return (n < 0 ? "-" : "") + "US$ " + Math.abs(n).toLocaleString("es-AR");
    }

    pct(value) {
        return (value || 0).toLocaleString("es-AR", { maximumFractionDigits: 1 }) + " %";
    }

    signClass(value) {
        return value < 0 ? "text-danger" : "text-success";
    }

    shortDate(value) {
        if (!value) {
            return "";
        }
        const parts = value.split("-");
        return parts[2] + "/" + parts[1];
    }

    openLine(line) {
        const d = this.state.data;
        if (!line.account_ids || !line.account_ids.length) {
            return;
        }
        this.action.doAction({
            type: "ir.actions.act_window",
            name: line.label + " · " + d.month_label,
            res_model: "account.move.line",
            views: [
                [false, "list"],
                [false, "form"],
            ],
            domain: [
                ["account_id", "in", line.account_ids],
                ["date", ">=", d.date_from],
                ["date", "<=", d.date_to],
                ["parent_state", "=", "posted"],
                ["company_id", "=", d.company_id],
            ],
            target: "current",
        });
    }
}

registry.category("actions").add("cristal_tablero.main", CristalTablero);
