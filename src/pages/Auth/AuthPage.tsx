import React, { useState } from 'react';
import { Lock, Mail, ShieldCheck, Sparkles, UserCheck } from 'lucide-react';
import { useAppStore } from '@/store/useAppStore';
import { ApiError } from '@/api/client';

export function AuthPage() {
  const login = useAppStore((s) => s.login);
  const register = useAppStore((s) => s.register);
  const authNotice = useAppStore((s) => s.authNotice);
  const clearAuthNotice = useAppStore((s) => s.clearAuthNotice);

  const [mode, setMode] = useState<'login' | 'register'>('login');
  const [email, setEmail] = useState('');
  const [password, setPassword] = useState('');
  const [displayName, setDisplayName] = useState('');
  const [isAdultConfirmed, setIsAdultConfirmed] = useState(false);
  const [isSubmitting, setIsSubmitting] = useState(false);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);

  const switchMode = (next: 'login' | 'register') => {
    setMode(next);
    setErrorMsg(null);
    clearAuthNotice();
  };

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setErrorMsg(null);
    clearAuthNotice();

    const cleanEmail = email.trim();
    if (!cleanEmail) {
      setErrorMsg('Please enter your email address.');
      return;
    }

    if (mode === 'register') {
      if (displayName.trim().length < 2) {
        setErrorMsg('Display name must contain at least 2 characters.');
        return;
      }
      if (password.length < 10 || password.length > 128) {
        setErrorMsg('Password must be between 10 and 128 characters.');
        return;
      }
      if (!isAdultConfirmed) {
        setErrorMsg('You must confirm you are 18 or older to register.');
        return;
      }
    }

    setIsSubmitting(true);
    try {
      if (mode === 'login') {
        await login(cleanEmail, password);
      } else {
        await register({
          email: cleanEmail,
          password,
          displayName: displayName.trim(),
          isAdultConfirmed,
        });
      }
    } catch (err) {
      if (err instanceof ApiError) {
        const detailIssue = err.details?.[0]?.issue;
        setErrorMsg(detailIssue ? `${err.message} (${detailIssue})` : err.message);
      } else {
        setErrorMsg(err instanceof Error ? err.message : 'Authentication failed.');
      }
    } finally {
      setIsSubmitting(false);
    }
  };

  return (
    <div className="flex min-h-screen items-center justify-center bg-neutral-50 px-4 py-10 dark:bg-neutral-950">
      <div className="w-full max-w-md space-y-6 rounded-3xl border border-neutral-200 bg-white p-7 shadow-sm dark:border-neutral-800 dark:bg-neutral-900">
        {/* Brand */}
        <div className="flex items-center gap-3">
          <div className="flex h-11 w-11 items-center justify-center rounded-2xl bg-violet-600 text-white shadow-sm">
            <Sparkles className="h-5 w-5" />
          </div>
          <div>
            <h1 className="text-xl font-bold tracking-tight text-neutral-900 dark:text-neutral-100">
              FitMirror Studio
            </h1>
            <p className="text-xs text-neutral-500 dark:text-neutral-400">
              AI Virtual Try-On · Private Workspace
            </p>
          </div>
        </div>

        {authNotice && (
          <div className="rounded-xl border border-amber-200 bg-amber-50 px-3.5 py-2.5 text-xs text-amber-900 dark:border-amber-800/60 dark:bg-amber-950/30 dark:text-amber-200">
            {authNotice}
          </div>
        )}

        {/* Tabs */}
        <div className="grid grid-cols-2 gap-1.5 rounded-xl bg-neutral-100 p-1 dark:bg-neutral-800">
          <button
            type="button"
            onClick={() => switchMode('login')}
            className={`rounded-lg py-2 text-xs font-semibold transition ${
              mode === 'login'
                ? 'bg-white text-neutral-900 shadow-xs dark:bg-neutral-900 dark:text-neutral-100'
                : 'text-neutral-600 hover:text-neutral-900 dark:text-neutral-300'
            }`}
          >
            Sign In
          </button>
          <button
            type="button"
            onClick={() => switchMode('register')}
            className={`rounded-lg py-2 text-xs font-semibold transition ${
              mode === 'register'
                ? 'bg-white text-neutral-900 shadow-xs dark:bg-neutral-900 dark:text-neutral-100'
                : 'text-neutral-600 hover:text-neutral-900 dark:text-neutral-300'
            }`}
          >
            Create Account
          </button>
        </div>

        <form onSubmit={handleSubmit} className="space-y-4">
          {mode === 'register' && (
            <div>
              <label
                htmlFor="auth-display-name"
                className="mb-1.5 block text-xs font-semibold text-neutral-700 dark:text-neutral-300"
              >
                Display Name
              </label>
              <input
                id="auth-display-name"
                type="text"
                value={displayName}
                onChange={(e) => setDisplayName(e.target.value)}
                required
                minLength={2}
                maxLength={100}
                placeholder="Alex Mercer"
                className="w-full rounded-xl border border-neutral-200 bg-neutral-50 px-3.5 py-2.5 text-sm text-neutral-900 focus:border-violet-500 focus:bg-white focus:outline-none dark:border-neutral-700 dark:bg-neutral-800 dark:text-neutral-100"
              />
            </div>
          )}

          <div>
            <label
              htmlFor="auth-email"
              className="mb-1.5 block text-xs font-semibold text-neutral-700 dark:text-neutral-300"
            >
              Email Address
            </label>
            <div className="relative">
              <Mail className="pointer-events-none absolute top-1/2 left-3.5 h-4 w-4 -translate-y-1/2 text-neutral-400" />
              <input
                id="auth-email"
                type="email"
                autoComplete="email"
                value={email}
                onChange={(e) => setEmail(e.target.value)}
                required
                placeholder="you@example.com"
                className="w-full rounded-xl border border-neutral-200 bg-neutral-50 py-2.5 pr-3.5 pl-10 text-sm text-neutral-900 focus:border-violet-500 focus:bg-white focus:outline-none dark:border-neutral-700 dark:bg-neutral-800 dark:text-neutral-100"
              />
            </div>
          </div>

          <div>
            <label
              htmlFor="auth-password"
              className="mb-1.5 block text-xs font-semibold text-neutral-700 dark:text-neutral-300"
            >
              Password
            </label>
            <div className="relative">
              <Lock className="pointer-events-none absolute top-1/2 left-3.5 h-4 w-4 -translate-y-1/2 text-neutral-400" />
              <input
                id="auth-password"
                type="password"
                autoComplete={mode === 'login' ? 'current-password' : 'new-password'}
                value={password}
                onChange={(e) => setPassword(e.target.value)}
                required
                placeholder={mode === 'register' ? '10–128 characters' : 'Enter password'}
                className="w-full rounded-xl border border-neutral-200 bg-neutral-50 py-2.5 pr-3.5 pl-10 text-sm text-neutral-900 focus:border-violet-500 focus:bg-white focus:outline-none dark:border-neutral-700 dark:bg-neutral-800 dark:text-neutral-100"
              />
            </div>
          </div>

          {mode === 'register' && (
            <label className="flex cursor-pointer items-start gap-2.5 rounded-xl border border-neutral-200 bg-neutral-50/70 p-3 text-xs text-neutral-700 dark:border-neutral-800 dark:bg-neutral-800/50 dark:text-neutral-300">
              <input
                type="checkbox"
                checked={isAdultConfirmed}
                onChange={(e) => setIsAdultConfirmed(e.target.checked)}
                className="mt-0.5 h-4 w-4 shrink-0 accent-violet-600"
              />
              <span>
                I confirm I am <strong>18 years or older</strong> and accept the FitMirror Privacy Notice
                (<code className="text-[11px]">v1-2026-12</code>). Uploaded photos remain strictly private
                and are never used for AI model training.
              </span>
            </label>
          )}

          {errorMsg && (
            <div
              role="alert"
              className="rounded-xl border border-rose-200 bg-rose-50 px-3.5 py-2.5 text-xs font-medium text-rose-700 dark:border-rose-800/60 dark:bg-rose-950/30 dark:text-rose-300"
            >
              {errorMsg}
            </div>
          )}

          <button
            type="submit"
            disabled={isSubmitting}
            className="flex w-full items-center justify-center gap-2 rounded-xl bg-violet-600 px-4 py-2.5 text-sm font-semibold text-white transition hover:bg-violet-700 disabled:opacity-60"
          >
            {mode === 'login' ? (
              <>
                <UserCheck className="h-4 w-4" />
                {isSubmitting ? 'Signing In...' : 'Sign In'}
              </>
            ) : (
              <>
                <ShieldCheck className="h-4 w-4" />
                {isSubmitting ? 'Creating Account...' : 'Create Account'}
              </>
            )}
          </button>
        </form>

        <p className="text-center text-[11px] text-neutral-400 dark:text-neutral-500">
          Open testing access · Zero generation limits · Private signed S3 storage
        </p>
      </div>
    </div>
  );
}
