export interface Option {
  value: string;
  title: string;
  about?: string;
}

export const PRESET_OPTIONS: Option[] = [
  { value: 'auto', title: 'Automático', about: 'segue a voz se a música for cantada; senão, os instrumentos' },
  {
    value: 'smart',
    title: 'Inteligente (testa várias)',
    about: 'gera 6 versões com formas diferentes, dá a mesma nota a todas e destaca a maior; bem mais demorado',
  },
  { value: 'voice', title: 'Só a voz', about: 'fica em silêncio quando ninguém canta' },
  {
    value: 'instrument',
    title: 'Instrumentos',
    about: 'gera duas versões: uma da música inteira e outra sem voz, baixo e bateria',
  },
];

export const METHOD_OPTIONS: Option[] = [
  {
    value: 'auto',
    title: 'Automático',
    about: 'voz quando há canto, instrumentos no resto; escolhe a parte sozinho (só áudio)',
  },
  {
    value: 'melobass',
    title: 'Melodia + baixo (estilo 1 bit)',
    about: 'como o automático, com as frases ligadas e toques do baixo nas pausas e notas longas; uma voz só',
  },
  { value: 'melody', title: 'Transcrição de notas', about: 'reconhece as notas da música e encaixa no ritmo' },
  {
    value: 'exact',
    title: 'Afinação exata',
    about: 'uma voz ou instrumento solo, na frequência em que foi tocado (só áudio)',
  },
  {
    value: 'vocalpitch',
    title: 'Voz da música (RMVPE)',
    about:
      'mede a melodia cantada direto na música, na afinação em que foi cantada (só áudio; 1ª vez baixa 362 MB)',
  },
  {
    value: 'mt3',
    title: 'YourMT3+',
    about:
      'transcrição de vários instrumentos mais precisa que a padrão, porém lenta em CPU (só áudio; 1ª vez baixa 536 MB)',
  },
  {
    value: 'noteblock',
    title: 'Estilo Note Block (Minecraft)',
    about: 'uma batida por tique (0,1 s), nas 25 notas do note block',
  },
  {
    value: 'all',
    title: 'Todas as trilhas misturadas',
    about: 'só para .mid e .nbs: mistura as trilhas em vez de escolher a melodia',
  },
];

export const STEM_OPTIONS: Option[] = [
  { value: 'mix', title: 'mix', about: 'a música inteira, sem separar' },
  { value: 'other', title: 'other', about: 'melodia em sintetizadores e outros instrumentos' },
  { value: 'vocals', title: 'vocals', about: 'voz cantada' },
  { value: 'piano', title: 'piano' },
  { value: 'guitar', title: 'guitar', about: 'guitarra e violão' },
];

export const SEPARATOR_OPTIONS: Option[] = [
  { value: 'demucs', title: 'Demucs', about: 'rápido (cerca de 1 min por música de 3 min em um PC comum)' },
  { value: 'demucs_hq', title: 'Demucs fino', about: '4 modelos afinados: menos vazamento, cerca de 4x mais lento' },
  {
    value: 'roformer',
    title: 'RoFormer (voz)',
    about: 'o melhor para isolar a voz; nas outras partes usa o Demucs (1ª vez baixa ~0,9 GB)',
  },
];
