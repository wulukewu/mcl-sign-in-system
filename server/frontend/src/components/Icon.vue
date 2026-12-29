<script>
const paths = {
  home: 'M3 4h7v9H3zM14 4h7v5h-7zM3 17h7v3H3zM14 13h7v7h-7z',
  schedule: 'M5 5h14q2 0 2 2v12q0 2-2 2H5q-2 0-2-2V7q0-2 2-2ZM7 3v4m10-4v4M3 10h18M7 14h2m4 0h4M7 17h4',
  history: 'M3 11a9 9 0 1 1 1 6M3 5v6h6m3-4v6l3 2',
  settings: 'M4 7h5m6 0h5M4 17h10m6 0h0M15 7a3 3 0 1 1-6 0 3 3 0 1 1 6 0Zm5 10a3 3 0 1 1-6 0 3 3 0 1 1 6 0Z',
  admin: 'M15 21v-2c0-6-12-6-12 0v2m9-13a3.5 3.5 0 1 1-7 0 3.5 3.5 0 1 1 7 0ZM16 5a3 3 0 0 1 0 6m2 4q4 1 3 6',
  logout: 'M10 3H4v18h6M9 12h12m-5-5 5 5-5 5',
  sun: 'M17 12a5 5 0 1 1-10 0 5 5 0 1 1 10 0ZM12 2v2m0 16v2M2 12h2m16 0h2M5 5l1 1m12 12 1 1M5 19l1-1M18 6l1-1',
  moon: 'M21 14A9 9 0 0 1 10 3a8 8 0 0 0 11 11ZM18 3v5m-2.5-2.5h5',
  check: 'M4 12l5 5L20 6',
  double: 'M2 12l5 5L17 6m-6 9 2 2 9-10',
  cross: 'M6 6l12 12M6 18 18 6',
  plus: 'M5 12h14M12 5v14',
  right: 'M4 12h16m-6-6 6 6-6 6',
  chevron: 'M9 5l7 7-7 7',
  clock: 'M21 12a9 9 0 1 1-18 0 9 9 0 1 1 18 0ZM12 7v5l3 2',
  pause: 'M6 5h3v14H6zm9 0h3v14h-3z',
  play: 'M6 4l13 8-13 8z',
  skip: 'M4 5l11 7-11 7zm15 0v14',
  undo: 'M8 5l-5 5 5 5M3 10h12a5 5 0 0 1 0 10h-4',
  alert: 'M10 5q2-4 4 0l8 13q1 3-2 3H4q-3 0-2-3zM12 10v4m0 3v.1',
  question: 'M21 12a9 9 0 1 1-18 0 9 9 0 1 1 18 0ZM9 9c0-4 6-4 6 0 0 2-3 2-3 5m0 3v.1',
  alarm: 'M20 13a8 8 0 1 1-16 0 8 8 0 1 1 16 0ZM12 8v5l3 2M2 6l4-4m12 0 4 4',
  limit: 'M3 18a10 10 0 1 1 18 0ZM12 14l4-5M6 12h1m5-5v1m5 5h1',
  refresh: 'M4 10a8 8 0 0 1 14-4l2 3m0-5v5h-5M20 14a8 8 0 0 1-14 4l-2-3m0 5v-5h5',
  signin: 'M14 3h6v18h-6M3 12h12m-5-5 5 5-5 5',
  signout: 'M10 3H4v18h6M9 12h12m-5-5 5 5-5 5',
  leave: 'M2 12a10 10 0 0 1 20 0c-2-2-5-2-7 0q-3-3-6 0-3-3-7 0ZM12 11v8a2 2 0 0 0 4 0',
  lock: 'M6 10h12q2 0 2 2v7q0 2-2 2H6q-2 0-2-2v-7q0-2 2-2ZM8 10V7a4 4 0 1 1 8 0v3m-4 4v3',
  portal: 'M13 10a5 5 0 1 1-3-3L20 17v4h-4v-3h-3l-5-5M7 8h.1',
  work: 'M3 7h18v13H3zM8 7V4h8v3M3 12q9 4 18 0m-9 1v3',
  notify: 'M3 17h18l-2-4v-3a7 7 0 1 0-14 0v3zM10 20q2 3 4 0',
  copy: 'M9 9h12v12H9zM5 15H3V3h12v2',
  edit: 'M4 16 17 3l4 4L8 20l-5 1zM14 6l4 4',
  batch: 'M3 6h7M3 12h5M3 18h4m4-3 8-8 3 3-8 8-4 1z',
  trash: 'M3 6h18M9 6V3h6v3M6 6l1 15h10l1-15m-8 5v6m4-6v6',
  more: 'M5 12v.3m7-.3v.3m7-.3v.3',
  link: 'M13 4h7v7m0-7L10 14M9 5H4v15h15v-5',
  auto: 'M13 2 4 14h7l-1 8 10-13h-8z',
  offline: 'M2 3l19 19M7 7Q4 8 2 10m9-5q6-1 11 4m-5 2 2 2m-9-2q-3 0-5 3m4 3q3-3 6 0m-3 3v.1',
}
</script>

<script setup>
defineProps({ name: String, size: { type: Number, default: 19 } })
</script>

<template>
  <svg aria-hidden="true" class="icon" :class="{ arrow: name === 'right' }" :width="size" :height="size" viewBox="0 0 24 24" fill="none"
    stroke="currentColor" :stroke-width="name === 'more' ? 3.5 : 1.8" stroke-linecap="round" stroke-linejoin="round">
    <path :d="paths[name]" />
  </svg>
</template>
