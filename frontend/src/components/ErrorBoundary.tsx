import { Component, type ErrorInfo, type ReactNode } from "react";

interface Props {
  children: ReactNode;
}

interface State {
  hasError: boolean;
  message: string;
}

/** Root error boundary so an unexpected render error never white-screens the app. */
export class ErrorBoundary extends Component<Props, State> {
  state: State = { hasError: false, message: "" };

  static getDerivedStateFromError(error: unknown): State {
    const message = error instanceof Error ? error.message : String(error ?? "Unexpected interface error.");
    return { hasError: true, message };
  }

  componentDidCatch(_error: unknown, _info: ErrorInfo): void {}

  render() {
    if (this.state.hasError) {
      return (
        <section className="panel error-boundary" role="alert">
          <h2>Something went wrong in the interface</h2>
          <p className="meta warn">{this.state.message || "Unexpected interface error."}</p>
          <button type="button" onClick={() => window.location.reload()}>
            Reload
          </button>
        </section>
      );
    }
    return this.props.children;
  }
}
