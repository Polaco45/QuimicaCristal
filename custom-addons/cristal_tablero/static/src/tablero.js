/** @odoo-module **/
// Tablero de ganancia: pestañas Resultado, Canales y clientes, Marketing, Caja y stock, Evolución.
// Cada pestaña pide sus datos al servidor la primera vez que se abre; todo se refresca cada 5 minutos.
import { registry } from "@web/core/registry";
import { Component, onWillStart, onWillUnmount, useState } from "@odoo/owl";
import { useService } from "@web/core/utils/hooks";

const REFRESH_MS = 5 * 60 * 1000;

const TABS = [
    { key: "resultado", label: "Resultado" },
    { key: "canales", label: "Canales y clientes" },
    { key: "marketing", label: "Marketing" },
    { key: "caja", label: "Caja y stock" },
    { key: "evolucion", label: "Evolución" },
];

const METHODS = {
    canales: "get_canales",
    marketing: "get_marketing",
    caja: "get_caja",
    evolucion: "get_evolucion",
};

export class CristalTablero extends Component {
    static template = "cristal_tablero.Tablero";
    static props = ["*"];

    setup() {
        this.orm = useService("orm");
        this.action = useService("action");
        this.tabs = TABS;
        this.state = useState({
            tab: "resultado",
            data: null,
            extra: {},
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
            this.state.extra = {};
            this.state.error = null;
            if (this.state.tab !== "resultado") {
                await this.loadTab(this.state.tab);
            }
            this.state.updatedAt = new Date().toLocaleTimeString("es-AR", {
                hour: "2-digit",
                minute: "2-digit",
            });
        } catch (e) {
            this.state.error = this.errorText(e);
        }
        this.state.loading = false;
    }

    errorText(e) {
        return (e && e.data && e.data.message) || (e && e.message) || "No se pudo cargar el tablero.";
    }

    async loadTab(tab) {
        const method = METHODS[tab];
        if (!method || this.state.extra[tab]) {
            return;
        }
        const kwargs = { company_id: this.state.companyId };
        if (tab === "canales" || tab === "marketing") {
            kwargs.month = this.state.month;
        }
        try {
            this.state.extra[tab] = await this.orm.call("cristal.tablero", method, [], kwargs);
        } catch (e) {
            this.state.extra[tab] = { error: this.errorText(e) };
        }
    }

    async setTab(tab) {
        this.state.tab = tab;
        await this.loadTab(tab);
    }

    goMonth(month) {
        if (!month) {
            return;
        }
        this.state.month = month;
        this.load();
    }

    openMonth(month) {
        this.state.tab = "resultado";
        this.goMonth(month);
    }

    cap(value) {
        return Math.max(0, Math.min(100, value || 0));
    }

    onCompanyChange(ev) {
        this.state.companyId = parseInt(ev.target.value, 10);
        this.load();
    }

    // ---------------------------------------------------------------- formato
    money(value) {
        const symbol = (this.state.data && this.state.data.currency_symbol) || "$";
        const n = Math.round(value || 0);
        const txt = Math.abs(n).toLocaleString("es-AR", { maximumFractionDigits: 0 });
        return (n < 0 ? "-" : "") + symbol + " " + txt;
    }

    usd(value, decimals = 0) {
        const n = value || 0;
        const txt = Math.abs(n).toLocaleString("es-AR", {
            minimumFractionDigits: decimals,
            maximumFractionDigits: decimals,
        });
        return (n < 0 ? "-" : "") + "US$ " + txt;
    }

    num(value, decimals = 0) {
        return (value || 0).toLocaleString("es-AR", {
            minimumFractionDigits: decimals,
            maximumFractionDigits: decimals,
        });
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

    alertClass(level) {
        return { danger: "alert-danger", warning: "alert-warning", info: "alert-info" }[level] || "alert-info";
    }

    fuenteBadge(state) {
        return {
            ok: ["text-bg-success", "conectada"],
            estimated: ["text-bg-warning", "estimando"],
            error: ["text-bg-danger", "con error"],
            off: ["text-bg-secondary", "sin conectar"],
        }[state] || ["text-bg-secondary", state];
    }

    // ---------------------------------------------------------------- navegación
    openLine(line) {
        const d = this.state.data;
        if (line.fuente_ids && line.fuente_ids.length && !(line.account_ids && line.account_ids.length)) {
            return this.openGastos(line.fuente_ids, line.label);
        }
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

    openGastos(fuenteIds, label) {
        const d = this.state.data;
        this.action.doAction({
            type: "ir.actions.act_window",
            name: (label || "Gastos en vivo") + " · " + d.month_label,
            res_model: "cristal.tablero.gasto",
            views: [
                [false, "list"],
                [false, "pivot"],
            ],
            domain: [
                ["fuente_id", "in", fuenteIds],
                ["date", ">=", d.date_from],
                ["date", "<=", d.date_to],
            ],
            target: "current",
        });
    }

    openRecord(model, id) {
        if (!id) {
            return;
        }
        this.action.doAction({
            type: "ir.actions.act_window",
            res_model: model,
            res_id: id,
            views: [[false, "form"]],
            target: "current",
        });
    }

    openAction(xmlId) {
        this.action.doAction(xmlId);
    }
}

registry.category("actions").add("cristal_tablero.main", CristalTablero);
