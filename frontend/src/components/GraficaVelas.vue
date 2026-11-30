<script setup lang="ts">
import { computed } from 'vue'
import type { Grafica } from '../api'

// Gráfica de velas (OHLC) con Bandas de Bollinger, órdenes, niveles de SL/TP de la posición abierta y RSI(14).
const props = defineProps<{ datos: Grafica | null; simbolo: string }>()
const W = 760, H = 300, HR = 90, PAD = { l: 58, r: 12, t: 12, b: 22 }

const dibujo = computed(() => {
  const todas = props.datos?.velas ?? []
  const n = Math.min(todas.length, 90)                        // últimas 90 velas para que se lean bien
  if (n < 2) return null
  const ini = todas.length - n
  const velas = todas.slice(ini)
  const ind = props.datos?.indicadores
  const corta = (s?: (number | null)[]) => (s ?? []).slice(ini)
  const sup = corta(ind?.bb_sup), inf = corta(ind?.bb_inf), med = corta(ind?.bb_media), rsi = corta(ind?.rsi14)
  const niv = props.datos?.niveles
  const valores = [...velas.map((v) => v.low), ...velas.map((v) => v.high),
    ...sup.filter((v): v is number => v != null), ...inf.filter((v): v is number => v != null),
    ...(niv ? [niv.stop, niv.objetivo].filter((v) => v > 0) : [])]
  const min = Math.min(...valores), max = Math.max(...valores), rango = max - min || 1
  const paso = (W - PAD.l - PAD.r) / n
  const x = (i: number) => PAD.l + paso * (i + 0.5)
  const y = (p: number) => PAD.t + ((max - p) * (H - PAD.t - PAD.b)) / rango
  const ancho = Math.max(1.5, paso * 0.62)
  const linea = (s: (number | null)[], yy: (v: number) => number) =>
    s.map((v, i) => (v == null ? '' : `${s[i - 1] == null ? 'M' : 'L'}${x(i).toFixed(1)},${yy(v).toFixed(1)}`)).join(' ')
  const yr = (v: number) => H + 18 + ((100 - v) * (HR - 26)) / 100
  const idx = new Map(velas.map((v, i) => [v.fecha, i]))
  const marcas = (props.datos?.ordenes ?? []).flatMap((o) => {
    const i = idx.get(o.fecha_vela)
    if (i === undefined) return []
    const j = Math.min(i + 1, velas.length - 1)
    return [{ x: x(j), y: y(o.precio), compra: o.accion === 'COMPRAR', texto: `${o.accion} ${o.fecha_vela} @ ${o.precio.toFixed(2)}` }]
  })
  return {
    velas: velas.map((v, i) => ({
      x: x(i), sube: v.close >= v.open, yH: y(v.high), yL: y(v.low),
      yC: Math.min(y(v.open), y(v.close)), alto: Math.max(1, Math.abs(y(v.open) - y(v.close))),
      texto: `${v.fecha} · O ${v.open.toFixed(2)} H ${v.high.toFixed(2)} L ${v.low.toFixed(2)} C ${v.close.toFixed(2)}`,
    })),
    ancho, marcas,
    bbSup: linea(sup, y), bbInf: linea(inf, y), bbMed: linea(med, y), rsi: linea(rsi, yr),
    rsiUlt: rsi[rsi.length - 1], yr70: yr(70), yr30: yr(30),
    niveles: niv ? [
      { y: y(niv.objetivo), texto: `TP ${niv.objetivo.toFixed(0)}`, clase: 'ok' },
      { y: y(niv.entrada), texto: `Entrada ${niv.entrada.toFixed(0)}`, clase: 'acento' },
      { y: y(niv.stop), texto: `SL ${niv.stop.toFixed(0)}`, clase: 'bad' },
    ] : [],
    ticks: [max, (max + min) / 2, min].map((p) => ({ y: y(p), texto: p.toLocaleString('es-MX', { maximumFractionDigits: 0 }) })),
    desde: velas[0]!.fecha, hasta: velas[velas.length - 1]!.fecha,
  }
})
</script>

<template>
  <section class="panel">
    <h2>Velas {{ simbolo }} · Bollinger, SL/TP y RSI</h2>
    <div class="tabla-wrap">
      <svg v-if="dibujo" :viewBox="`0 0 ${W} ${H + HR + 10}`" width="100%" style="min-width:520px" role="img"
           :aria-label="`Velas diarias de ${simbolo} con Bandas de Bollinger, órdenes y RSI`">
        <g v-for="t in dibujo.ticks" :key="t.texto">
          <line :x1="PAD.l" :x2="W - PAD.r" :y1="t.y" :y2="t.y" stroke="currentColor" stroke-opacity=".1" />
          <text :x="PAD.l - 6" :y="t.y + 4" text-anchor="end" font-size="11" fill="currentColor" opacity=".6">{{ t.texto }}</text>
        </g>
        <path :d="dibujo.bbSup" fill="none" stroke="var(--muted)" stroke-dasharray="4 3" stroke-width="1" />
        <path :d="dibujo.bbInf" fill="none" stroke="var(--muted)" stroke-dasharray="4 3" stroke-width="1" />
        <path :d="dibujo.bbMed" fill="none" stroke="var(--muted)" stroke-opacity=".6" stroke-width="1" />
        <g v-for="(v, k) in dibujo.velas" :key="k" :class="v.sube ? 'ok' : 'bad'">
          <line :x1="v.x" :x2="v.x" :y1="v.yH" :y2="v.yL" stroke="currentColor" stroke-width="1" />
          <rect :x="v.x - dibujo.ancho / 2" :y="v.yC" :width="dibujo.ancho" :height="v.alto"
                :fill="v.sube ? 'var(--panel)' : 'currentColor'" stroke="currentColor" stroke-width="1"><title>{{ v.texto }}</title></rect>
        </g>
        <g v-for="n in dibujo.niveles" :key="n.texto" :class="n.clase">
          <line :x1="PAD.l" :x2="W - PAD.r" :y1="n.y" :y2="n.y" stroke="currentColor" stroke-dasharray="6 4" stroke-width="1.2" />
          <text :x="W - PAD.r - 4" :y="n.y - 4" text-anchor="end" font-size="11" fill="currentColor">{{ n.texto }}</text>
        </g>
        <g v-for="(m, k) in dibujo.marcas" :key="'o' + k">
          <polygon v-if="m.compra" :points="`${m.x},${m.y - 10} ${m.x - 6},${m.y + 2} ${m.x + 6},${m.y + 2}`" fill="var(--ok)" stroke="var(--panel)"><title>{{ m.texto }}</title></polygon>
          <polygon v-else :points="`${m.x},${m.y + 10} ${m.x - 6},${m.y - 2} ${m.x + 6},${m.y - 2}`" fill="var(--bad)" stroke="var(--panel)"><title>{{ m.texto }}</title></polygon>
        </g>
        <text :x="PAD.l" :y="H - 4" font-size="11" fill="currentColor" opacity=".6">{{ dibujo.desde }}</text>
        <text :x="W - PAD.r" :y="H - 4" font-size="11" fill="currentColor" opacity=".6" text-anchor="end">{{ dibujo.hasta }}</text>
        <!-- RSI -->
        <text :x="PAD.l - 6" :y="dibujo.yr70 + 4" text-anchor="end" font-size="11" fill="currentColor" opacity=".6">70</text>
        <text :x="PAD.l - 6" :y="dibujo.yr30 + 4" text-anchor="end" font-size="11" fill="currentColor" opacity=".6">30</text>
        <line :x1="PAD.l" :x2="W - PAD.r" :y1="dibujo.yr70" :y2="dibujo.yr70" stroke="var(--bad)" stroke-opacity=".5" stroke-dasharray="3 3" />
        <line :x1="PAD.l" :x2="W - PAD.r" :y1="dibujo.yr30" :y2="dibujo.yr30" stroke="var(--ok)" stroke-opacity=".5" stroke-dasharray="3 3" />
        <path :d="dibujo.rsi" fill="none" stroke="var(--accent)" stroke-width="1.4" />
        <text :x="PAD.l" :y="H + 12" font-size="11" fill="currentColor" opacity=".7">RSI(14) {{ dibujo.rsiUlt != null ? dibujo.rsiUlt.toFixed(1) : '—' }}</text>
      </svg>
      <p v-else class="just">Aún no hay velas guardadas para graficar.</p>
    </div>
    <p class="just">Vela hueca = sube · rellena = baja · línea punteada gris = Bollinger (20, 2σ) ·
      <span class="ok">▲ compra</span> · <span class="bad">▼ venta</span> ·
      con posición abierta se dibujan <span class="ok">TP</span>, entrada y <span class="bad">SL</span>.</p>
  </section>
</template>

<style scoped>
.acento { color: var(--accent); }
</style>
