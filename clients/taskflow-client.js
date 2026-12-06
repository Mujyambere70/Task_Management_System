// taskflow-client.js - a small JavaScript client for the TaskFlow REST API (version 1.4).
// Works in Node.js 18+ (built-in fetch) and in Deno. Do not put a key into a web page that other people open.
//
//   import { TaskFlow } from './taskflow-client.js';
//   const tf = new TaskFlow('https://michel-taskflow.fly.dev', process.env.TASKFLOW_KEY);
//   const open = await tf.tasks({ status: 'in_progress' });
//   const t = await tf.createTask('Call the client', { priority: 'high', due_date: '2026-12-24' });
//   await tf.updateTask(t.id, { status: 'done' });

export class TaskFlowError extends Error {
  constructor(status, message) { super(`${status}: ${message}`); this.status = status; }
}

export class TaskFlow {
  constructor(baseUrl, key, { retries = 2 } = {}) {
    this.base = baseUrl.replace(/\/+$/, '') + '/api/v1';
    this.key = key;
    this.retries = retries;
  }

  async call(method, path, body, query) {
    const q = query ? '?' + new URLSearchParams(Object.entries(query).filter(([, v]) => v !== undefined && v !== null && v !== '')) : '';
    for (let attempt = 0; ; attempt++) {
      const resp = await fetch(this.base + path + q, {
        method,
        headers: { Authorization: `Bearer ${this.key}`, 'Content-Type': 'application/json', Accept: 'application/json' },
        body: body === undefined ? undefined : JSON.stringify(body)
      });
      if (resp.status === 429 && attempt < this.retries) {        // too many requests: wait as the server says
        await new Promise(r => setTimeout(r, 1000 * (+resp.headers.get('Retry-After') || 5)));
        continue;
      }
      const data = await resp.json().catch(() => ({}));
      if (!resp.ok) throw new TaskFlowError(resp.status, data.error || resp.statusText);
      return data;
    }
  }

  me() { return this.call('GET', '/me'); }
  async projects() { return (await this.call('GET', '/projects')).projects; }
  async tasks(filters = {}) { return (await this.call('GET', '/tasks', undefined, filters)).tasks; }
  async task(id) { return (await this.call('GET', `/tasks/${id}`)).task; }
  async createTask(title, fields = {}) { return (await this.call('POST', '/tasks', { ...fields, title })).task; }
  async updateTask(id, fields) { return (await this.call('PATCH', `/tasks/${id}`, fields)).task; }
  deleteTask(id) { return this.call('DELETE', `/tasks/${id}`); }
  comment(id, body) { return this.call('POST', `/tasks/${id}/comments`, { body }); }
}
