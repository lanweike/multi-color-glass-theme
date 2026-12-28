const USER = 'lanweike';
const projects = document.querySelector('#projects');
const repoCount = document.querySelector('#repo-count');
const lastSync = document.querySelector('#last-sync');
document.querySelector('#year').textContent = new Date().getFullYear();

function decodeReadme(payload) {
  if (!payload?.content) return '';
  try { return decodeURIComponent(escape(atob(payload.content.replace(/\n/g, '')))); }
  catch { return atob(payload.content.replace(/\n/g, '')); }
}
function readmeIntro(markdown) {
  return markdown.replace(/^```[\s\S]*?```/gm, '').replace(/!\[[^\]]*\]\([^)]*\)/g, '')
    .replace(/<[^>]+>/g, '').replace(/^#+\s*/gm, '').replace(/[*_`>#-]/g, '')
    .split(/\n+/).map(x => x.trim()).find(x => x.length > 24) || '这个仓库暂时没有可提取的 README 简介。';
}
function card(repo, summary) {
  const updated = new Date(repo.updated_at).toLocaleDateString('zh-CN');
  const lang = repo.language || 'SOURCE';
  return `<article class="card"><div class="card-top"><h3><a href="${repo.html_url}" target="_blank" rel="noreferrer">${repo.name}</a></h3><span class="badge">${lang}</span></div><p class="description">${summary}</p><div class="meta"><span>★ ${repo.stargazers_count}</span><span>updated ${updated}</span></div></article>`;
}
async function load() {
  try {
    const response = await fetch(`https://api.github.com/users/${USER}/repos?per_page=100&sort=updated`);
    if (!response.ok) throw new Error(`GitHub API ${response.status}`);
    const repos = (await response.json()).filter(r => !r.fork && !r.archived);
    repoCount.textContent = `REPOS // ${repos.length} PUBLIC PROJECTS`;
    const summaries = await Promise.all(repos.map(async repo => {
      try { const r = await fetch(`https://api.github.com/repos/${USER}/${repo.name}/readme`, {headers:{Accept:'application/vnd.github+json'}}); return readmeIntro(decodeReadme(r.ok ? await r.json() : null)); }
      catch { return repo.description || 'README 暂时无法读取。'; }
    }));
    projects.innerHTML = repos.length ? repos.map((r,i) => card(r,summaries[i])).join('') : '<div class="error">暂时没有公开项目。</div>';
    lastSync.textContent = `SYNC // ${new Date().toLocaleTimeString('zh-CN',{hour:'2-digit',minute:'2-digit'})}`;
  } catch (error) { projects.innerHTML = `<div class="error">无法读取 GitHub 项目列表。请稍后刷新。</div>`; lastSync.textContent = 'SYNC // API UNAVAILABLE'; }
}
load();
