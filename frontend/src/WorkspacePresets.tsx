import {Input} from './FormControls';
import {useState} from 'react';
import {MAX_DOCK_WIDTH,validPanelPixels,dockablePanels,workspacePanels} from './workspaceLayout';

const prefix='tradeforge.workspace.';
const storeKey='tradeforge.presets.v1';
const enumSettings:Record<string,string[]> = {
  'chart-views':['1','2','3','4'], source:['MT5','MT5_SAVED','DUKASCOPY_SAVED','BINANCE_SPOT','DEMO'],
  'forex-symbol':['EURUSD','GBPUSD','USDJPY','XAUUSD'], 'show-smt':['on','off'],
  'comparison-placement':['Overlay','New pane'],
  density:['compact','comfortable'],
  'dock-side':['left','right'],
};
const frames=['M1','M3','M5','M15','M30','H1','H4','D1'];
type Preset={version:1;name:string;preferences:Record<string,string>};

const sessionHours=/^(session|kill)-v1-(asia|london|new-york)$/;

function validSetting(key:string,value:unknown):value is string {
  if(typeof value!=='string')return false;
  if(/^indicators-v1(?:-view-[234])?$/.test(key)){
    if(value.length>16000)return false;
    try{
      const entries:unknown=JSON.parse(value);
      return Array.isArray(entries)&&entries.length<=8&&entries.every(row=>
        row&&typeof row==='object'&&typeof row.id==='string'&&/^[a-zA-Z0-9_-]{1,40}$/.test(row.id)&&
        (row.period===undefined||typeof row.period==='string'));
    }catch{return false;}
  }
  if(value.length>64)return false;
  if(/^(view-[234]-)?indicator$/.test(key))return /^[a-zA-Z0-9_-]{1,40}$/.test(value);
  if(/^(view-[234]-)?indicator-period$/.test(key))return /^\d{0,5}$/.test(value);
  if(/^(view-[234]-)?analytical-timing$/.test(key))return ['LEGACY_RESEARCH','STRICT_CAUSAL'].includes(value);
  if(/^drawing-color-(primary|[234])$/.test(key))return /^#[a-fA-F0-9]{6}$/.test(value);
  if(key==='drawing-snap')return value==='on'||value==='off';
  if(Object.hasOwn(enumSettings,key))return enumSettings[key].includes(value);
  if(key==='dock-width')return value==='auto'||(/^\d{1,3}$/.test(value)&&Number(value)>0&&Number(value)<=MAX_DOCK_WIDTH);
  if(key==='bottom-row-height')return validPanelPixels(value);
  const panel=/^panel-([a-z]+)(-size|-position|-height)?$/.exec(key);
  if(panel && Object.hasOwn(workspacePanels,panel[1])){
    const id=panel[1] as keyof typeof workspacePanels;
    if(panel[2]==='-height'||panel[2]==='-size'&&dockablePanels.some(panel=>panel===id))return dockablePanels.some(panel=>panel===id)&&validPanelPixels(value);
    if(panel[2]==='-position')return dockablePanels.some(panel=>panel===id)&&['side','bottom'].includes(value);
    return panel[2]?value==='auto'||workspacePanels[id].sizes.includes(value):['shown','collapsed','minimized'].includes(value);
  }
  if(sessionHours.test(key)){
    const hours=/^((?:[01]\d|2[0-3]):[0-5]\d)-((?:[01]\d|2[0-3]):[0-5]\d)$/.exec(value);
    return Boolean(hours&&hours[1]<hours[2]);
  }
  if(/^(overlay|levels)-v1-(asia|london|new-york)$/.test(key))return value==='on'||value==='off';
  if(/^(timeframe|secondary-timeframe|view-[34]-frame)$/.test(key))return frames.includes(value);
  if(/^(broker-symbol|chart-comparison|view-[234]-symbol)$/.test(key))return /^[a-z0-9._#+-]{0,64}$/i.test(value);
  if(/^(candles-up|candles-down|comparison-up|comparison-down)$/.test(key))return /^#[0-9a-f]{6}$/i.test(value);
  if(key==='timezone'){
    if(value==='auto')return true;
    try{new Intl.DateTimeFormat('en',{timeZone:value});return true;}catch{return false;}
  }
  if(key==='command-shortcut')return ['Ctrl+K','Ctrl+Shift+K','Alt+K'].includes(value);
  if(/^link-(crosshair|range|zoom|instrument|timeframe|replay)$/.test(key))return ['on','off'].includes(value);
  if(/^smt-(width|alignment|tolerance|confirmation)$/.test(key))return /^\d+(\.\d+)?$/.test(value)&&Number(value)<=100;
  return false;
}

export function parsePreset(raw:unknown):Preset {
  if(!raw||typeof raw!=='object')throw new Error('Invalid preset');
  const {version,name,preferences}=raw as Partial<Preset>;
  if(version!==1||typeof name!=='string'||!name.trim()||name.length>60||
    !preferences||typeof preferences!=='object'||Array.isArray(preferences))throw new Error('Invalid preset schema');
  const values=Object.entries(preferences);
  if(values.some(([key,value])=>!validSetting(key,value)))throw new Error('Preset contains unsupported settings');
  return {version:1,name:name.trim(),preferences:Object.fromEntries(values)};
}

export function listPresets():Preset[] {
  try {
    const list:unknown=JSON.parse(localStorage.getItem(storeKey)??'[]');
    return Array.isArray(list)?list.slice(0,20).map(parsePreset):[];
  }catch{return [];}
}

export function restorePreset(item:Preset){
  if(!window.confirm('Apply these workspace preferences and reload TradeForge?'))return;
  for(const [key,value] of Object.entries(item.preferences))localStorage.setItem(prefix+key,value);
  window.location.reload();
}

export function WorkspacePresets() {
  const [presets,setPresets]=useState(listPresets);
  const [name,setName]=useState('');
  const [error,setError]=useState('');
  const [renaming,setRenaming]=useState<string>();
  const [newName,setNewName]=useState('');
  function store(preset:Preset,replace?:string) {
    if(presets.some(item=>item.name===preset.name&&item.name!==replace))throw new Error('This preset name already exists');
    const next=[...presets.filter(item=>item.name!==replace),preset];
    if(next.length>20)throw new Error('Delete a preset before saving another');
    localStorage.setItem(storeKey,JSON.stringify(next));setPresets(next);setName('');setError('');
  }
  function attempt(fn:()=>void){try{fn();}catch(reason){setError((reason as Error).message);}}
  function capture() {
    const preferences:Record<string,string>={};
    for(let i=0;i<localStorage.length;i++){
      const stored=localStorage.key(i);
      if(!stored?.startsWith(prefix))continue;
      const key=stored.slice(prefix.length);const value=localStorage.getItem(stored);
      if(validSetting(key,value))preferences[key]=value;
    }
    for(const suffix of ['','-view-2','-view-3','-view-4']){
      const key='indicators-v1'+suffix;
      preferences[key]??='[]';
    }
    preferences['dock-width']??='auto';
    store(parsePreset({version:1,name,preferences}));
  }
  return <section className="card data-trust">
    <h2>Workspace presets</h2>
    <div className="research-controls">
      <label>Preset name<Input value={name} maxLength={60} onChange={e=>setName(e.target.value)}/></label>
      <button className="btn btn-primary" disabled={!name.trim()} onClick={()=>attempt(capture)}>Save current workspace</button>
      <label>Import preset JSON<Input type="file" accept=".json,application/json" onChange={async event=>{
        const file=event.target.files?.[0];event.target.value='';
        if(!file)return;
        if(file.size>100000){setError('Preset file exceeds 100 KB');return;}
        try{store(parsePreset(JSON.parse(await file.text())));}catch(reason){setError((reason as Error).message);}
      }}/></label>
    </div>
    <button className="small-tool" onClick={()=>attempt(()=>{
      if(!window.confirm('Reset chart and workspace preferences to defaults?'))return;
      const keys=Array.from({length:localStorage.length},(_,index)=>localStorage.key(index));
      keys.forEach(key=>{
        if(!key?.startsWith(prefix))return;
        const preference=key.slice(prefix.length);
        if(validSetting(preference,localStorage.getItem(key))||sessionHours.test(preference))localStorage.removeItem(key);
      });
      window.location.reload();
    })}>Restore default preferences</button>
    {error&&<p role="alert">{error}</p>}
    {presets.map(item=><div className="research-controls" key={item.name}>
      <strong>{item.name}</strong>
      {renaming===item.name?<><label>New name<Input value={newName} maxLength={60} onChange={event=>setNewName(event.target.value)}/></label>
        <button className="small-tool" onClick={()=>attempt(()=>{store(parsePreset({...item,name:newName}),item.name);setRenaming(undefined);})}>Save name</button>
        <button className="small-tool" onClick={()=>setRenaming(undefined)}>Cancel rename</button></>:
        <button className="small-tool" onClick={()=>{setRenaming(item.name);setNewName(item.name);}}>Rename</button>}
      <button className="small-tool" onClick={()=>attempt(()=>{
        let number=2;
        const base=item.name.slice(0,51);
        while(presets.some(saved=>saved.name===`${base} (${number})`))number++;
        store({...item,name:`${base} (${number})`});
      })}>Duplicate</button>
      <button className="small-tool" onClick={()=>attempt(()=>{
        restorePreset(item);
      })}>Restore</button>
      <a className="small-tool" download="tradeforge-workspace.json" href={'data:application/json;charset=utf-8,'+encodeURIComponent(JSON.stringify(item,null,2))}>Export</a>
      <button className="small-tool" onClick={()=>attempt(()=>{
        if(!window.confirm('Delete this workspace preset?'))return;
        const next=presets.filter(preset=>preset.name!==item.name);localStorage.setItem(storeKey,JSON.stringify(next));setPresets(next);
      })}>Delete</button>
    </div>)}
  </section>;
}
