export interface ApplicationFilters {
  statuses?: string[];
  variants?: string[];
  platforms?: string[];
  companies?: string[];
  dateFrom?: string;
  dateTo?: string;
  search?: string;
  sort?: string;
  limit?: number;
  page?: number;
}

export interface FacetCounts {
  statuses: Record<string, number>;
  variants: Record<string, number>;
  platforms: Record<string, number>;
  companies: Record<string, number>;
  total: number;
}
