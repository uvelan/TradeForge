import { Component, type ErrorInfo, type ReactNode } from 'react';

export interface ErrorBoundaryProps {
  children: ReactNode;
  label?: string;
  resetKey?: string | number;
  fullPage?: boolean;
  onReset?: () => void;
}

interface ErrorBoundaryState {
  hasError: boolean;
  message: string;
}

function describeError(error: unknown): string {
  const raw = error instanceof Error ? error.message : typeof error === 'string' ? error : '';
  const trimmed = raw.trim();
  if (!trimmed) return 'An unexpected rendering error occurred.';
  return trimmed.length > 240 ? trimmed.slice(0, 237) + '…' : trimmed;
}

export class ErrorBoundary extends Component<ErrorBoundaryProps, ErrorBoundaryState> {
  state: ErrorBoundaryState = { hasError: false, message: '' };

  static getDerivedStateFromError(error: unknown): ErrorBoundaryState {
    return { hasError: true, message: describeError(error) };
  }

  componentDidCatch(error: Error, info: ErrorInfo) {
    console.error(`[ErrorBoundary${this.props.label ? `:${this.props.label}` : ''}]`, error, info.componentStack);
  }

  componentDidUpdate(prevProps: ErrorBoundaryProps) {
    if (this.state.hasError && prevProps.resetKey !== this.props.resetKey) {
      this.setState({ hasError: false, message: '' });
    }
  }

  private handleReset = () => {
    this.setState({ hasError: false, message: '' });
    this.props.onReset?.();
  };

  render() {
    if (!this.state.hasError) return this.props.children;
    const { label, fullPage } = this.props;
    return (
      <div
        role="alert"
        style={{
          display: 'flex',
          flexDirection: 'column',
          alignItems: 'flex-start',
          justifyContent: fullPage ? 'center' : 'flex-start',
          gap: '12px',
          minHeight: fullPage ? '100vh' : undefined,
          padding: fullPage ? '32px' : '20px',
          margin: fullPage ? 0 : '8px 0',
          background: 'var(--tf-bg-surface, #111c2b)',
          color: 'var(--tf-text-primary, #eef5fc)',
          border: fullPage ? 'none' : '1px solid var(--tf-bear-border, rgba(248, 113, 113, 0.38))',
          borderRadius: fullPage ? 0 : 'var(--tf-radius-lg, 12px)',
          fontFamily: 'var(--tf-font-sans, system-ui, -apple-system, sans-serif)',
        }}
      >
        <h2
          style={{
            margin: 0,
            fontSize: fullPage ? '1.375rem' : '1rem',
            fontFamily: 'var(--tf-font-display, system-ui, sans-serif)',
            color: 'var(--tf-bear, #f87171)',
          }}
        >
          Something went wrong{label ? ` in ${label}` : ''}
        </h2>
        <p
          style={{
            margin: 0,
            maxWidth: '68ch',
            fontSize: '0.875rem',
            color: 'var(--tf-text-secondary, #b2c5d8)',
            lineHeight: 1.5,
          }}
        >
          {this.state.message}
        </p>
        <div style={{ display: 'flex', flexWrap: 'wrap', gap: '8px' }}>
          <button
            type="button"
            onClick={this.handleReset}
            style={{
              minHeight: '36px',
              padding: '6px 14px',
              borderRadius: 'var(--tf-radius-md, 8px)',
              border: '1px solid var(--tf-accent-border, rgba(54, 214, 173, 0.35))',
              background: 'var(--tf-accent-soft, rgba(54, 214, 173, 0.14))',
              color: 'var(--tf-accent, #36d6ad)',
              fontWeight: 600,
              fontSize: '0.875rem',
              cursor: 'pointer',
            }}
          >
            Retry
          </button>
          {fullPage && (
            <button
              type="button"
              onClick={() => window.location.reload()}
              style={{
                minHeight: '36px',
                padding: '6px 14px',
                borderRadius: 'var(--tf-radius-md, 8px)',
                border: '1px solid var(--tf-border-default, #293e54)',
                background: 'var(--tf-bg-surface-elevated, #172536)',
                color: 'var(--tf-text-primary, #eef5fc)',
                fontWeight: 500,
                fontSize: '0.875rem',
                cursor: 'pointer',
              }}
            >
              Reload page
            </button>
          )}
        </div>
      </div>
    );
  }
}
