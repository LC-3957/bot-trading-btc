<script setup lang="ts">
import type { Comparacion } from '../api'

defineProps<{ c: Comparacion | null }>()
const pct = (v: number | null | undefined) => (v == null ? '—' : `${(v * 100).toFixed(2)} %`)
const num = (v: number | null | undefined) => (v == null ? '—' : !isFinite(v) ? '∞' : v.toFixed(2))
</script>

<template>
  <section class="panel">
    <h2>Comparación contra estrategias simples</h2>
    <p v-if="!c || !c.ciclos" class="just">Se calcula cuando haya ciclos registrados (en vivo o replay).</p>
    <template v-else>
      <p class="just">Periodo {{ c.periodo?.[0] }} a {{ c.periodo?.[1] }} · {{ c.ciclos }} ciclos · mismo costo ({{ pct(c.costo) }})
        y deslizamiento ({{ pct(c.deslizamiento) }}) para todas.</p>
      <div class="tabla-wrap">
        <table class="tabla">
          <thead><tr><th>Estrategia</th><th>Rend. neto</th><th>Máx. DD</th><th>Ops.</th><th>Win rate (IC 95 %)</th>
            <th>Expectativa</th><th>Profit factor</th><th>Sharpe</th></tr></thead>
          <tbody>
            <tr v-for="f in c.estrategias" :key="f.estrategia">
              <td>{{ f.estrategia }}</td>
              <td class="num" :class="f.rendimiento_neto >= 0 ? 'ok' : 'bad'">{{ pct(f.rendimiento_neto) }}
                <span v-if="f.percentil_5 != null" class="muted"><br>p5 {{ pct(f.percentil_5) }} · p95 {{ pct(f.percentil_95) }}</span></td>
              <td class="num">{{ pct(f.max_drawdown) }}</td><td class="num">{{ f.operaciones ?? '—' }}</td>
              <td class="num">{{ pct(f.win_rate) }}<span v-if="f.win_rate_ic95" class="muted"><br>{{ pct(f.win_rate_ic95[0]) }}–{{ pct(f.win_rate_ic95[1]) }}</span></td>
              <td class="num">{{ pct(f.expectativa) }}</td><td class="num">{{ num(f.profit_factor) }}</td>
              <td class="num">{{ num(f.sharpe) }}</td>
            </tr>
          </tbody>
        </table>
      </div>
      <p class="just" v-if="c.p_valor_azar != null">
        <b>Contra el azar:</b> {{ pct(c.p_valor_azar) }} de 1,000 simulaciones al azar igualaron o superaron al agente
        <span :class="c.p_valor_azar < 0.05 ? 'ok' : 'warn'">({{ c.p_valor_azar < 0.05 ? 'no se explica por suerte' : 'puede ser suerte' }})</span>.
        <template v-if="c.diferencia_backtest_paper != null"> <b>Backtest ↔ paper:</b> diferencia {{ pct(c.diferencia_backtest_paper) }}.</template>
      </p>
    </template>
  </section>
</template>

<style scoped>
.muted { color: var(--muted); font-size: .78rem; }
</style>
