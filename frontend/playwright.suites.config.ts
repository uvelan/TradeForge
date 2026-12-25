import { defineConfig, type PlaywrightTestConfig, type Project } from "@playwright/test";
import { browserConfig } from "./playwright.config";

/**
 * Consolidated configuration for TradeForge's self-contained secondary
 * Playwright suites (the 7 CI-active suites plus standalone non-env-guarded
 * `capacity` and `recorded`).
 *
 * Each suite uses an isolated temporary storage directory and a dedicated
 * loopback API/UI server pair (`workers: 1`). Because Playwright configures
 * `webServer` at the top level rather than per project, invoke one server
 * group per command:
 *
 *   npx playwright test --config playwright.suites.config.ts --project=recording
 *   npx playwright test --config playwright.suites.config.ts --project=availability
 *   npx playwright test --config playwright.suites.config.ts --project=receipt --project=playback
 *
 * Use `--list` without `--project` to inspect all consolidated projects.
 * Original `playwright.<suite>.config.ts` files are retained untouched pending
 * owner approval for removal; see `docs/PLAYWRIGHT_PROJECT_MAP.md`.
 */
interface SuiteSpec {
  readonly name: string;
  readonly app: string;
  readonly bundled: boolean;
  readonly testDir: string;
  readonly testMatch?: string | RegExp | ReadonlyArray<string | RegExp>;
  readonly outputDir: string;
  readonly timeout?: number;
  readonly use?: Project["use"];
}

export const SUITE_SPECS: readonly SuiteSpec[] = [
  // CI-active secondary suites (scripts/verify_changes.py BROWSERS[1:])
  {
    name: "recording",
    app: "research_backend.tests.recording_browser_app:app",
    bundled: false,
    testDir: "./recording-e2e",
    outputDir: "./test-results/recording",
  },
  {
    name: "availability",
    app: "research_backend.tests.smt_recorded_browser_app:app",
    bundled: true,
    testDir: "./availability-e2e",
    outputDir: "./test-results/availability",
  },
  {
    name: "receipt",
    app: "research_backend.tests.smt_recorded_browser_app:app",
    bundled: false,
    testDir: "./receipt-e2e",
    outputDir: "./test-results/receipt",
  },
  {
    name: "playback",
    app: "research_backend.tests.smt_recorded_browser_app:app",
    bundled: false,
    testDir: "./playback-e2e",
    outputDir: "./test-results/playback",
  },
  {
    name: "bookmarks",
    app: "research_backend.tests.smt_recorded_browser_app:app",
    bundled: false,
    testDir: "./bookmark-e2e",
    outputDir: "./test-results/bookmarks",
  },
  {
    name: "recorded-clock",
    app: "research_backend.tests.smt_recorded_browser_app:app",
    bundled: false,
    testDir: "./recorded-clock-e2e",
    outputDir: "./test-results/recorded-clock",
  },
  {
    name: "mt5-clock",
    app: "research_backend.tests.mt5_clock_browser_app:app",
    bundled: false,
    testDir: "./mt5-clock-e2e",
    outputDir: "./test-results/mt5-clock",
  },
  // Standalone non-CI suites with no external storage env requirement
  {
    name: "capacity",
    app: "research_backend.tests.recorded_browser_app:app",
    bundled: false,
    testDir: "./capacity-e2e",
    outputDir: "./test-results/capacity",
    use: {
      viewport: { width: 1536, height: 900 },
      trace: "off",
      video: "off",
    },
  },
  {
    name: "recorded",
    app: "research_backend.tests.recorded_browser_app:app",
    bundled: false,
    testDir: "./recorded-e2e",
    outputDir: "./recorded-test-results",
    use: {
      serviceWorkers: "block",
      trace: "off",
      screenshot: "off",
      video: "off",
    },
  },
];

const SUITES_BY_NAME = new Map<string, SuiteSpec>(
  SUITE_SPECS.map((suite) => [suite.name, suite]),
);

function parseRequestedProjects(argv: readonly string[]): string[] {
  const requested: string[] = [];
  for (let i = 0; i < argv.length; i += 1) {
    const arg = argv[i];
    if (arg === "--") {
      break;
    }
    if (arg === "--project" && i + 1 < argv.length) {
      requested.push(argv[i + 1]);
      i += 1;
    } else if (arg.startsWith("--project=")) {
      requested.push(arg.slice("--project=".length));
    }
  }
  const envSuite =
    process.env.TEST_WORKER_INDEX !== undefined
      ? process.env.__TRADEFORGE_PW_ACTIVE_SUITE?.trim() || process.env.TRADEFORGE_PW_SUITE?.trim()
      : process.env.TRADEFORGE_PW_SUITE?.trim();
  if (requested.length === 0 && envSuite) {
    requested.push(...envSuite.split(",").map((s) => s.trim()).filter(Boolean));
  }
  return requested;
}

function serverKey(suite: SuiteSpec): string {
  return `${suite.app}::bundled=${suite.bundled}`;
}

function resolveActiveSuites(argv: readonly string[]): SuiteSpec[] | null {
  const dashIndex = argv.indexOf("--");
  const flagArgs = dashIndex >= 0 ? argv.slice(0, dashIndex) : argv;
  const requested = [...new Set(parseRequestedProjects(flagArgs))];
  const isWorker = process.env.TEST_WORKER_INDEX !== undefined;
  const isListOnly = flagArgs.includes("--list");

  if (requested.length === 0) {
    if (isListOnly || isWorker) {
      return null;
    }
    const validNames = SUITE_SPECS.map((suite) => suite.name).join(", ");
    throw new Error(
      `Specify --project=<name> (or TRADEFORGE_PW_SUITE) when running playwright.suites.config.ts. Valid projects: ${validNames}`,
    );
  }

  const matched = requested.map((name) => {
    const suite = SUITES_BY_NAME.get(name);
    if (!suite) {
      const validNames = SUITE_SPECS.map((entry) => entry.name).join(", ");
      throw new Error(
        `Unknown Playwright suite project "${name}". Valid projects: ${validNames}`,
      );
    }
    return suite;
  });

  const keys = new Set(matched.map(serverKey));
  if (keys.size > 1 && !isListOnly) {
    const summary = matched.map((s) => `${s.name} (${serverKey(s)})`).join(", ");
    throw new Error(
      `Selected projects require different webServer backends/modes and cannot share one run: ${summary}. Invoke one server group per command.`,
    );
  }

  if (!isWorker) {
    // Propagate selected suite(s) into forked Playwright worker processes (which receive no CLI args).
    process.env.__TRADEFORGE_PW_ACTIVE_SUITE = matched.map((s) => s.name).join(",");
  }

  return matched;
}

const activeSuites = resolveActiveSuites(process.argv.slice(2));
const activeSuite = activeSuites?.[0] ?? null;
const base: PlaywrightTestConfig = browserConfig(
  activeSuite?.app ?? SUITE_SPECS[0].app,
  undefined,
  activeSuite?.bundled ?? false,
);

const projects: Project[] = (activeSuites ?? SUITE_SPECS).map((suite) => ({
  name: suite.name,
  testDir: suite.testDir,
  ...(suite.testMatch !== undefined ? { testMatch: suite.testMatch } : {}),
  ...(suite.timeout !== undefined ? { timeout: suite.timeout } : {}),
  outputDir: suite.outputDir,
  use: {
    ...base.use,
    ...suite.use,
  },
}));

export default defineConfig({
  ...base,
  // Omit top-level testDir so each project strictly resolves its own directory.
  testDir: undefined,
  ...(activeSuites && activeSuites.length === 1 ? { outputDir: activeSuites[0].outputDir } : {}),
  projects,
});
