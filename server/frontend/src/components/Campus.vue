<template>
  <!-- 從山稜、校舍到前景的樹列，留出中央的日輪。 -->
  <svg class="campus" viewBox="0 0 480 160" aria-hidden="true" fill="none">
    <defs>
      <g id="campus-tree">
        <path d="M0 2C-17 2-15-14-10-17C-14-27-9-33-5-33Q0-46 6-33Q15-28 10-18C18-9 12 3 0 2Z" fill="currentColor"/>
        <path d="M0 10v-37m0 21-7-8m7 3 6-8" stroke="var(--skyline)" stroke-width="1.4"/>
      </g>
      <pattern id="campus-windows" width="11" height="14" patternUnits="userSpaceOnUse">
        <path d="M2 2h6v7H2z" fill="var(--skyline)"/>
        <path d="M2 2h6v2H2z" fill="var(--violet)"/>
      </pattern>
    </defs>
    <path d="M0 47 42 25l18 12 18-4 55 31 26 6 36 21 43 7 35-12 20 3 38-21 23-4 48-27 18 4 44-25 16 2v142H0Z" fill="var(--arc)" opacity=".2"/>
    <path d="M0 74 52 50l33 10 24 16 33-4 61 32 63 3 57-19 24-3 34-18 14 4 36-20 15 2 34-16v123H0Z" fill="var(--arc)" opacity=".27"/>
    <path d="M0 74 52 50l33 10 24 16 33-4 61 32m63 3 57-19 24-3 34-18 14 4 36-20 15 2 34-16" stroke="var(--arc)" opacity=".5"/>
    <path d="M22 31q7-2 10 3 1-6 10-8m16-14q5 0 7 4 2-5 7-5m34 27q5-1 8 3 2-5 8-6" stroke="var(--violet)" stroke-linecap="round" stroke-width="1.8"/>
    <g fill="var(--skyline)">
      <path d="M0 95h16V76h27V62h48v24h33v10h33v28h166V80h44V60h11V43h47v31h48v42h7v44H0Z"/>
      <path d="M38 62h58v5H38zm335-21h57v6h-57zm17-10h24v10h-24z"/>
    </g>
    <path d="M47 70h40v40H47zm47 18h27v23H94zm235-4h33v29h-33zm53-32h39v55h-39zm47 28h39v35h-39z" fill="url(#campus-windows)" opacity=".7"/>
    <path d="M38 62h58m-5 24h33m249-45h57m-52 6h47m0 27h48" stroke="var(--violet)" stroke-width="2"/>
    <path d="M57 86h6v7h-6zm22-14h6v7h-6zm319-14h6v7h-6zm12 14h6v7h-6zm33 14h6v7h-6z" fill="var(--lime)"/>
    <g color="var(--trees)">
      <use href="#campus-tree" transform="translate(110 114) scale(.8)"/>
      <use href="#campus-tree" transform="translate(133 118)"/>
      <use href="#campus-tree" transform="translate(155 121) scale(.7)"/>
      <use href="#campus-tree" transform="translate(327 119) scale(.8)"/>
      <use href="#campus-tree" transform="translate(346 115)"/>
      <use href="#campus-tree" transform="translate(454 114) scale(1.3)"/>
    </g>
    <path d="M0 92Q97 95 144 116T273 122Q384 91 480 105v55H0Z" fill="var(--trees)"/>
    <path d="M0 102Q86 97 136 119T269 126Q360 101 480 107" stroke="var(--lime)" opacity=".45"/>
    <path d="M0 114Q69 104 178 135T365 130Q422 111 480 115v45H0Z" fill="var(--skyline)"/>
    <path d="M0 124Q63 114 145 134m-145 1q63-10 138 4m144 3q59 4 106-11t92-8m-163 26q29-1 76-13t87-5" stroke="var(--arc)" opacity=".42"/>
    <g color="var(--foreground)">
      <use href="#campus-tree" transform="translate(15 122) scale(1.9)"/>
      <use href="#campus-tree" transform="translate(48 128) scale(1.3)"/>
      <use href="#campus-tree" transform="translate(74 132)"/>
      <use href="#campus-tree" transform="translate(376 144) scale(.9)"/>
      <use href="#campus-tree" transform="translate(405 140) scale(1.35)"/>
      <use href="#campus-tree" transform="translate(442 133)"/>
      <use href="#campus-tree" transform="translate(479 126) scale(1.9)"/>
      <path d="M0 124q72-4 156 36H0Zm480-3q-69 4-169 39h169Z" fill="currentColor"/>
    </g>
  </svg>
</template>

<style scoped>
.campus {
  --skyline: #343559;
  --trees: #647b67;
  --foreground: #1c2731;
  position: absolute;
  inset: auto 0 0;
  width: 100%;
  pointer-events: none;
}
:root[data-theme="light"] .campus {
  --skyline: #aaa2da;
  --trees: #86b58c;
  --foreground: #39665b;
}
@media (max-width: 700px) {
  .campus { mask-image: linear-gradient(90deg, black 14%, transparent 38% 62%, black 86%); }
}
</style>
