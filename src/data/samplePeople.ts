import elenaBase from '@/assets/models/elena-base.jpg';
import marcusBase from '@/assets/models/marcus-base.jpg';
import claraBase from '@/assets/models/clara-base.jpg';
import kenjiBase from '@/assets/models/kenji-base.jpg';
import { PersonModel } from '@/types';

export const SAMPLE_PEOPLE: PersonModel[] = [
  {
    id: 'p-elena',
    name: 'Elena Vance',
    styleTag: 'Editorial Tailoring',
    bodyType: 'Athletic / Balanced',
    skinTone: 'Warm Medium-Tan',
    hairStyle: 'Long Dark Waves',
    heightCm: 173,
    pose: 'Front Studio Stand',
    description:
      'South Asian studio model suited for structured tailoring, crisp shirting, and smart-casual layered looks.',
    profileImage: elenaBase,
    fullBodyImage: elenaBase,
    previewImage: elenaBase,
    measurements: {
      chest: '88 cm',
      waist: '68 cm',
      shoulder: '40 cm',
    },
  },
  {
    id: 'p-marcus',
    name: 'Marcus Sterling',
    styleTag: 'Executive & Heritage',
    bodyType: 'Tall / Broad-Shouldered',
    skinTone: 'Deep Rich',
    hairStyle: 'Short Taper Fade',
    heightCm: 186,
    pose: 'Front Studio Stand',
    description:
      'Tall broad-shouldered studio model ideal for formal blazers, structured outerwear, and classic menswear.',
    profileImage: marcusBase,
    fullBodyImage: marcusBase,
    previewImage: marcusBase,
    measurements: {
      chest: '104 cm',
      waist: '84 cm',
      shoulder: '47 cm',
    },
  },
  {
    id: 'p-clara',
    name: 'Clara Lindqvist',
    styleTag: 'Nordic Minimalist',
    bodyType: 'Petite / Slender',
    skinTone: 'Fair Neutral',
    hairStyle: 'Sleek Blonde Bob',
    heightCm: 164,
    pose: 'Front Studio Stand',
    description:
      'Scandinavian minimalist studio model showcasing tonal layering, relaxed blazers, and clean silhouettes.',
    profileImage: claraBase,
    fullBodyImage: claraBase,
    previewImage: claraBase,
    measurements: {
      chest: '82 cm',
      waist: '63 cm',
      shoulder: '37 cm',
    },
  },
  {
    id: 'p-kenji',
    name: 'Kenji Takahashi',
    styleTag: 'Modern Street & Studio',
    bodyType: 'Lean / Medium',
    skinTone: 'Light-Medium Warm',
    hairStyle: 'Textured Dark Crop',
    heightCm: 177,
    pose: 'Front Studio Stand',
    description:
      'Contemporary Tokyo-inspired studio model suited for boxy tees, technical bombers, and tapered denim.',
    profileImage: kenjiBase,
    fullBodyImage: kenjiBase,
    previewImage: kenjiBase,
    measurements: {
      chest: '94 cm',
      waist: '76 cm',
      shoulder: '43 cm',
    },
  },
];
