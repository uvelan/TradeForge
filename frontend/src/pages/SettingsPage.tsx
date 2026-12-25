import { Archive, BookOpen, CloudOff, ExternalLink, ShieldCheck } from 'lucide-react';
import { CandleColorSettings } from '../candleColors';
import { CommandSettings } from '../CommandPalette';
import { Badge, Card, SectionTitle } from '../components';
import { SelectControl } from '../FormControls';
import { ResearchStatus } from '../markets/DailyEvidence';
import { ProviderSettings } from '../markets/ProviderPanel';
import { mt5Disabled } from '../providerMode';
import { TimezonePicker } from '../timezone';
import { WorkspacePresets } from '../WorkspacePresets';
import { PageHeading } from './shared';

export default function SettingsPage({
  density,
  onDensity,
}: {
  density: 'compact' | 'comfortable';
  onDensity: (value: 'compact' | 'comfortable') => void;
}) {
  return (
    <>
      <PageHeading title="Platform settings" />
      <div className="settings-layout">
        <Card className="settings-display">
          <SectionTitle title="Application configuration" />
          <TimezonePicker />
          <label className="field">
            Workspace density{' '}
            <SelectControl
              value={density}
              onChange={e => onDensity(e.target.value === 'comfortable' ? 'comfortable' : 'compact')}
            >
              <option value="compact">Compact</option>
              <option value="comfortable">Comfortable</option>
            </SelectControl>
          </label>
          <CandleColorSettings />
        </Card>
        <div className="settings-tools">
          <WorkspacePresets />
          <CommandSettings />
        </div>
      </div>
      <ResearchStatus venue="FX" />
      {!mt5Disabled && <ProviderSettings venue="FX" />}
      <div className="settings-layout">
        <Card>
          <SectionTitle title="Local environment" />
          <div className="settings-list">
            <div>
              <span>Persistence</span>
              <strong>SQLite (WAL)</strong>
            </div>
            <div>
              <span>Market archive</span>
              <strong>Parquet · Zstandard</strong>
            </div>
            <div>
              <span>Network binding</span>
              <strong>127.0.0.1</strong>
            </div>
            <div>
              <span>AI workflow</span>
              <strong>Manual ZIP / JSON</strong>
            </div>
            <div>
              <span>Order execution</span>
              <Badge tone="green">DISABLED</Badge>
            </div>
          </div>
        </Card>
        <Card>
          <SectionTitle title="Important operational notes" />
          <div className="settings-notes">
            <div>
              <ShieldCheck size={18} />
              <span>Live trading functions are intentionally unavailable.</span>
            </div>
            <div>
              <Archive size={18} />
              <span>Copy data directory and verify database recovery on a separate storage device.</span>
            </div>
            <div>
              <CloudOff size={18} />
              <span>Historical research and journal work offline once datasets are imported.</span>
            </div>
            <div>
              <BookOpen size={18} />
              <span>AI findings are untrusted until checked against source evidence.</span>
            </div>
          </div>
          <a href="/research/docs" className="btn btn-outline full" target="_blank" rel="noreferrer">
            Open API documentation <ExternalLink size={15} />
          </a>
        </Card>
      </div>
    </>
  );
}
