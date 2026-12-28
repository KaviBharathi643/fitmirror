import { GarmentSubcategory } from '@/types';

interface GarmentVisualParams {
  subcategory: GarmentSubcategory;
  colorHex: string;
  secondaryColorHex?: string;
  pattern: 'Solid' | 'Striped' | 'Checked' | 'Textured' | 'Herringbone' | 'Minimal Print';
}

function adjustHex(hex: string, amount: number): string {
  const clean = hex.replace('#', '');
  if (clean.length !== 6) return hex;
  const num = parseInt(clean, 16);
  const r = Math.min(255, Math.max(0, (num >> 16) + amount));
  const g = Math.min(255, Math.max(0, ((num >> 8) & 0x00ff) + amount));
  const b = Math.min(255, Math.max(0, (num & 0x0000ff) + amount));
  return `#${((1 << 24) + (r << 16) + (g << 8) + b).toString(16).slice(1)}`;
}

export function createGarmentProductSvgDataUri(params: GarmentVisualParams): string {
  const { subcategory, colorHex, secondaryColorHex, pattern } = params;
  const lightTone = adjustHex(colorHex, 24);
  const darkTone = adjustHex(colorHex, -28);
  const deepTone = adjustHex(colorHex, -46);
  const accent = secondaryColorHex || adjustHex(colorHex, 42);
  const isVeryDark = parseInt(colorHex.replace('#', ''), 16) < 0x333333;
  const lineStroke = isVeryDark ? 'rgba(255,255,255,0.22)' : 'rgba(15,23,42,0.18)';
  const buttonFill = isVeryDark ? '#CBD5E1' : '#334155';

  let patternDef = '';
  let fillAttr = 'url(#garmentGrad)';

  if (pattern === 'Striped') {
    patternDef = `
      <pattern id="pat" width="12" height="12" patternUnits="userSpaceOnUse">
        <rect width="12" height="12" fill="url(#garmentGrad)" />
        <line x1="0" y1="0" x2="0" y2="12" stroke="${accent}" stroke-opacity="0.35" stroke-width="3" />
      </pattern>`;
    fillAttr = 'url(#pat)';
  } else if (pattern === 'Checked') {
    patternDef = `
      <pattern id="pat" width="16" height="16" patternUnits="userSpaceOnUse">
        <rect width="16" height="16" fill="url(#garmentGrad)" />
        <path d="M 16 0 L 0 0 0 16" fill="none" stroke="${accent}" stroke-opacity="0.32" stroke-width="2" />
      </pattern>`;
    fillAttr = 'url(#pat)';
  } else if (pattern === 'Herringbone' || pattern === 'Textured') {
    patternDef = `
      <pattern id="pat" width="8" height="8" patternUnits="userSpaceOnUse">
        <rect width="8" height="8" fill="url(#garmentGrad)" />
        <path d="M0 4 L4 0 L8 4 M0 8 L4 4 L8 8" fill="none" stroke="${lineStroke}" stroke-width="0.9" />
      </pattern>`;
    fillAttr = 'url(#pat)';
  }

  let bodySvg = '';

  if (subcategory === 'Formal Shirts' || subcategory === 'Casual Shirts') {
    const isFormal = subcategory === 'Formal Shirts';
    bodySvg = `
      <path d="M126 62 L76 82 L44 176 L78 188 L98 118 L98 286 Q160 296 222 286 L222 118 L242 188 L276 176 L244 82 L194 62 Q160 76 126 62 Z"
        fill="${fillAttr}" stroke="${darkTone}" stroke-width="2" stroke-linejoin="round" filter="url(#softShadow)"/>
      <!-- Placket & Collar -->
      <path d="M126 62 L160 92 L194 62 Q160 52 126 62 Z" fill="${lightTone}" stroke="${darkTone}" stroke-width="1.6"/>
      <path d="M126 62 L144 98 L160 88 Z" fill="${lightTone}" stroke="${darkTone}" stroke-width="1.6"/>
      <path d="M194 62 L176 98 L160 88 Z" fill="${lightTone}" stroke="${darkTone}" stroke-width="1.6"/>
      <rect x="155" y="88" width="10" height="198" fill="${lightTone}" fill-opacity="0.45" stroke="${lineStroke}" stroke-width="1"/>
      ${[108, 138, 168, 198, 228, 258].map((y) => `<circle cx="160" cy="${y}" r="2.8" fill="${buttonFill}"/>`).join('')}
      ${!isFormal ? `<rect x="180" y="128" width="28" height="32" rx="3" fill="none" stroke="${lineStroke}" stroke-width="1.5"/>` : ''}
      <!-- Cuffs -->
      <rect x="44" y="168" width="35" height="12" rx="2" transform="rotate(18 60 174)" fill="${lightTone}" stroke="${darkTone}" stroke-width="1.2"/>
      <rect x="241" y="168" width="35" height="12" rx="2" transform="rotate(-18 258 174)" fill="${lightTone}" stroke="${darkTone}" stroke-width="1.2"/>
    `;
  } else if (subcategory === 'T-Shirts' || subcategory === 'Polo Shirts') {
    const isPolo = subcategory === 'Polo Shirts';
    bodySvg = `
      <path d="M124 66 L68 92 L50 144 L88 158 L98 122 L98 282 Q160 288 222 282 L222 122 L232 158 L270 144 L252 92 L196 66 Q160 84 124 66 Z"
        fill="${fillAttr}" stroke="${darkTone}" stroke-width="2" stroke-linejoin="round" filter="url(#softShadow)"/>
      <path d="M124 66 Q160 88 196 66" fill="none" stroke="${darkTone}" stroke-width="6" stroke-linecap="round"/>
      ${
        isPolo
          ? `<path d="M122 64 L145 96 L160 86 L175 96 L198 64 Q160 56 122 64 Z" fill="${lightTone}" stroke="${darkTone}" stroke-width="1.6"/>
             <rect x="155" y="86" width="10" height="44" fill="${lightTone}" stroke="${lineStroke}" stroke-width="1"/>
             <circle cx="160" cy="100" r="2.6" fill="${buttonFill}"/><circle cx="160" cy="118" r="2.6" fill="${buttonFill}"/>`
          : ''
      }
      ${
        pattern === 'Minimal Print'
          ? `<rect x="128" y="132" width="64" height="36" rx="4" fill="none" stroke="${accent}" stroke-opacity="0.7" stroke-width="1.8"/>
             <line x1="140" y1="150" x2="180" y2="150" stroke="${accent}" stroke-opacity="0.7" stroke-width="2.5"/>`
          : ''
      }
    `;
  } else if (subcategory === 'Sweatshirts') {
    bodySvg = `
      <path d="M122 64 L74 84 L42 184 L74 196 L98 122 L98 272 L222 272 L222 122 L246 196 L278 184 L246 84 L198 64 Q160 80 122 64 Z"
        fill="${fillAttr}" stroke="${darkTone}" stroke-width="2" stroke-linejoin="round" filter="url(#softShadow)"/>
      <path d="M122 64 Q160 86 198 64" fill="none" stroke="${darkTone}" stroke-width="8" stroke-linecap="round"/>
      <path d="M144 82 L160 100 L176 82" fill="none" stroke="${lineStroke}" stroke-width="1.5"/>
      <!-- Ribbed hem & cuffs -->
      <rect x="98" y="256" width="124" height="16" rx="2" fill="${darkTone}" fill-opacity="0.35" stroke="${darkTone}" stroke-width="1.4"/>
      <rect x="42" y="176" width="34" height="14" rx="2" transform="rotate(20 58 182)" fill="${darkTone}" fill-opacity="0.35" stroke="${darkTone}" stroke-width="1.2"/>
      <rect x="244" y="176" width="34" height="14" rx="2" transform="rotate(-20 260 182)" fill="${darkTone}" fill-opacity="0.35" stroke="${darkTone}" stroke-width="1.2"/>
    `;
  } else if (subcategory === 'Blazers' || subcategory === 'Formal Blazers' || subcategory === 'Casual Blazers') {
    bodySvg = `
      <path d="M124 58 L70 80 L40 186 L74 196 L96 120 L96 286 L154 286 L160 270 L166 286 L224 286 L224 120 L246 196 L280 186 L250 80 L196 58 Q160 72 124 58 Z"
        fill="${fillAttr}" stroke="${deepTone}" stroke-width="2.2" stroke-linejoin="round" filter="url(#softShadow)"/>
      <!-- Lapels -->
      <path d="M124 58 L112 104 L132 114 L158 180 L144 64 Z" fill="${lightTone}" stroke="${deepTone}" stroke-width="1.6"/>
      <path d="M196 58 L208 104 L188 114 L162 180 L176 64 Z" fill="${lightTone}" stroke="${deepTone}" stroke-width="1.6"/>
      <path d="M144 64 L160 180 L176 64 Z" fill="#E2E8F0" fill-opacity="0.35"/>
      <!-- Buttons & pockets -->
      <circle cx="160" cy="196" r="4" fill="${buttonFill}"/>
      <circle cx="160" cy="228" r="4" fill="${buttonFill}"/>
      <line x1="112" y1="224" x2="144" y2="224" stroke="${deepTone}" stroke-width="2.5" stroke-linecap="round"/>
      <line x1="176" y1="224" x2="208" y2="224" stroke="${deepTone}" stroke-width="2.5" stroke-linecap="round"/>
      <line x1="180" y1="138" x2="204" y2="134" stroke="${deepTone}" stroke-width="2" stroke-linecap="round"/>
    `;
  } else if (subcategory === 'Jackets') {
    bodySvg = `
      <path d="M122 60 L70 82 L40 184 L74 196 L96 120 L96 276 L224 276 L224 120 L246 196 L280 184 L250 82 L198 60 Q160 72 122 60 Z"
        fill="${fillAttr}" stroke="${deepTone}" stroke-width="2.2" stroke-linejoin="round" filter="url(#softShadow)"/>
      <!-- Stand collar & zip -->
      <rect x="122" y="48" width="76" height="18" rx="4" fill="${darkTone}" stroke="${deepTone}" stroke-width="1.6"/>
      <line x1="160" y1="66" x2="160" y2="276" stroke="${buttonFill}" stroke-width="3" stroke-dasharray="4 2"/>
      <rect x="155" y="72" width="10" height="14" rx="2" fill="${buttonFill}"/>
      <!-- Slash pockets & hem -->
      <line x1="114" y1="202" x2="134" y2="236" stroke="${deepTone}" stroke-width="2.5" stroke-linecap="round"/>
      <line x1="206" y1="202" x2="186" y2="236" stroke="${deepTone}" stroke-width="2.5" stroke-linecap="round"/>
      <rect x="96" y="262" width="128" height="14" fill="${darkTone}" fill-opacity="0.4"/>
    `;
  } else {
    // Lower body: Formal Trousers, Jeans, Chinos
    const isJeans = subcategory === 'Jeans';
    const isFormal = subcategory === 'Formal Trousers';
    bodySvg = `
      <path d="M104 52 L216 52 L226 144 L214 300 L170 300 L160 154 L150 300 L106 300 L94 144 Z"
        fill="${fillAttr}" stroke="${deepTone}" stroke-width="2.2" stroke-linejoin="round" filter="url(#softShadow)"/>
      <!-- Waistband -->
      <rect x="103" y="52" width="114" height="18" rx="2" fill="${darkTone}" stroke="${deepTone}" stroke-width="1.5"/>
      <circle cx="160" cy="61" r="3" fill="${buttonFill}"/>
      <line x1="160" y1="70" x2="160" y2="112" stroke="${lineStroke}" stroke-width="1.6"/>
      <!-- Belt loops -->
      ${[116, 140, 180, 204].map((x) => `<rect x="${x}" y="52" width="5" height="18" fill="${deepTone}" fill-opacity="0.45"/>`).join('')}
      <!-- Pockets & center crease -->
      <path d="M104 74 Q122 92 126 112" fill="none" stroke="${lineStroke}" stroke-width="1.8"/>
      <path d="M216 74 Q198 92 194 112" fill="none" stroke="${lineStroke}" stroke-width="1.8"/>
      ${
        isFormal
          ? `<line x1="130" y1="90" x2="128" y2="292" stroke="${lightTone}" stroke-opacity="0.45" stroke-width="1.6"/>
             <line x1="190" y1="90" x2="192" y2="292" stroke="${lightTone}" stroke-opacity="0.45" stroke-width="1.6"/>`
          : ''
      }
      ${
        isJeans
          ? `<line x1="108" y1="290" x2="148" y2="290" stroke="#F59E0B" stroke-opacity="0.65" stroke-width="1.5" stroke-dasharray="3 2"/>
             <line x1="172" y1="290" x2="212" y2="290" stroke="#F59E0B" stroke-opacity="0.65" stroke-width="1.5" stroke-dasharray="3 2"/>`
          : ''
      }
    `;
  }

  const svg = `<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 320 340" width="320" height="340">
    <defs>
      <linearGradient id="bg" x1="0" y1="0" x2="0" y2="1">
        <stop offset="0%" stop-color="#FAFAFB"/>
        <stop offset="100%" stop-color="#F1F2F6"/>
      </linearGradient>
      <linearGradient id="garmentGrad" x1="0" y1="0" x2="1" y2="1">
        <stop offset="0%" stop-color="${lightTone}"/>
        <stop offset="55%" stop-color="${colorHex}"/>
        <stop offset="100%" stop-color="${darkTone}"/>
      </linearGradient>
      <filter id="softShadow" x="-15%" y="-10%" width="130%" height="130%">
        <feDropShadow dx="0" dy="10" stdDeviation="10" flood-color="#0F172A" flood-opacity="0.12"/>
      </filter>
      ${patternDef}
    </defs>
    <rect width="320" height="340" fill="url(#bg)"/>
    <ellipse cx="160" cy="306" rx="78" ry="10" fill="#0F172A" fill-opacity="0.06"/>
    ${bodySvg}
  </svg>`;

  return `data:image/svg+xml;utf8,${encodeURIComponent(svg)}`;
}
