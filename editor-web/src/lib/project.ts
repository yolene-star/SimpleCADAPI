// A tab owns one project for its lifetime. Other tabs and CLI clients keep their own scope.
export function projectPrefix(search: string) {
  const id = new URLSearchParams(search).get("project");
  if (id === null) return "";
  return "/p/" + (/^[a-f0-9]{32}$/.test(id) ? id : "invalid");
}

export const prefix = projectPrefix(typeof window === "undefined" ? "" : window.location.search);
export const projectId = prefix.slice(3);
export const projectKey = (key: string) => prefix ? key + ":" + projectId : key;
export const projectUrl = (url: string) => url.startsWith("/api/") ? prefix + url : url;

export function projectFetch(url: string, options?: RequestInit) {
  return fetch(projectUrl(url), options);
}

export type Project = {id: string; name: string};

export function switchProject(id: string) {
  const url = new URL(window.location.href);
  if (id) url.searchParams.set("project", id);
  else url.searchParams.delete("project");
  window.location.assign(url.href);
}
