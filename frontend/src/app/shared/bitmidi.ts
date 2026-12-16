import type { Api } from '../core/api';
import type { CatalogPage } from './catalog-search';

/** O BitMidi só é pesquisado: quem baixa o arquivo é a pessoa. */
export const bitmidiFetch =
  (api: Api, found: string) =>
  async (query: string, page: number): Promise<CatalogPage> => {
    const data = await api.get<{ results: { name: string; url: string }[]; has_next: boolean }>(
      `/api/bitmidi/search?q=${encodeURIComponent(query)}&page=${page}`,
    );
    return {
      rows: data.results.map((r) => ({ key: r.url, title: r.name, href: r.url })),
      hasNext: data.has_next,
      message: data.results.length ? found : 'Nada encontrado. Tente o nome em inglês.',
    };
  };
