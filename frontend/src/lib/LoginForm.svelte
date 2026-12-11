<script lang="ts">
  import { invalidateAll } from '$app/navigation';
  import { supabaseBrowser } from '$lib/supabase';

  let { onDone = () => {} }: { onDone?: () => void } = $props();

  const supabase = supabaseBrowser();
  let mode = $state<'signin' | 'signup'>('signin');
  let email = $state('');
  let password = $state('');
  let busy = $state(false);
  let error = $state<string | null>(null);
  let info = $state<string | null>(null);

  async function submit(e: SubmitEvent) {
    e.preventDefault();
    busy = true;
    error = null;
    info = null;
    const { data, error: err } =
      mode === 'signin'
        ? await supabase.auth.signInWithPassword({ email, password })
        : await supabase.auth.signUp({ email, password });
    busy = false;
    if (err) {
      error = err.message;
      return;
    }
    if (mode === 'signup' && !data.session) {
      info = 'Check your e-mail to confirm the account, then sign in.';
      return;
    }
    await invalidateAll();
    onDone();
  }
</script>

<form class="login-form" onsubmit={submit}>
  <label>
    <span>E-mail</span>
    <input type="email" bind:value={email} autocomplete="email" required />
  </label>
  <label>
    <span>Password</span>
    <input
      type="password"
      bind:value={password}
      autocomplete={mode === 'signin' ? 'current-password' : 'new-password'}
      minlength="6"
      required
    />
  </label>
  {#if error}<p class="msg err" role="alert">{error}</p>{/if}
  {#if info}<p class="msg">{info}</p>{/if}
  <div class="row">
    <button class="primary" type="submit" disabled={busy}>
      {busy ? '…' : mode === 'signin' ? 'Sign in' : 'Create account'}
    </button>
    <button
      type="button"
      class="link"
      onclick={() => {
        mode = mode === 'signin' ? 'signup' : 'signin';
        error = info = null;
      }}
    >
      {mode === 'signin' ? 'Create an account' : 'I already have an account'}
    </button>
  </div>
</form>

<style>
  .login-form { display: grid; gap: 0.75rem; min-width: 18rem; }
  label { display: grid; gap: 0.25rem; font-size: 0.85rem; }
  input {
    padding: 0.55rem 0.7rem;
    border: 1px solid var(--border, #555);
    border-radius: 6px;
    background: var(--bg-inset, transparent);
    color: inherit;
    font: inherit;
  }
  .row { display: flex; align-items: center; gap: 1rem; flex-wrap: wrap; }
  .link { background: none; border: 0; padding: 0; color: inherit; text-decoration: underline; cursor: pointer; font-size: 0.85rem; }
  .msg { margin: 0; font-size: 0.85rem; }
  .err { color: #e5484d; }
</style>
