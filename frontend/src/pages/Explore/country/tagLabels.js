export const tagSlug = (tag) => tag.toLowerCase().replace(/[^a-z0-9]+/g, "_");
export const tagLabel = (t, tag) => t(`country.tags.${tagSlug(tag)}`);
