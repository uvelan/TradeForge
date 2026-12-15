import { createContext, useContext } from 'react';
import { useAction } from './model';

export const JournalNavigation=createContext<((id:string)=>Promise<void>)|undefined>(undefined);
export function JournalLink({id}:{id:string}) {
  const open=useContext(JournalNavigation);
  const {busy,run,error}=useAction();
  if(!open)return <span>Learning journal · {id}</span>;
  return <><button type="button" disabled={busy} onClick={()=>run(()=>open(id))}>Open journal · {id.slice(0,10)}</button>
    {error&&<p role="alert">{error}</p>}</>;
}
