// Run once before mounting React, including in Strict Mode. Only a fixed
// outcome message survives the exchange. Never persist the redirect payload.
import {readDeskSetting, saveDeskSetting} from './model';

export let kiteReturn: string | undefined;
export function clearKiteReturn() { kiteReturn=undefined; }

// Other tabs re-read the local server. No account details or tokens cross tabs.
const channelName='tradeforge.kite.changed';
export function notifyKiteChange() {
  if(typeof BroadcastChannel==='undefined')return;
  const channel=new BroadcastChannel(channelName);
  channel.postMessage('refresh');
  channel.close();
}
export function watchKiteChanges(refresh:()=>void) {
  if(typeof BroadcastChannel==='undefined')return ()=>{};
  const channel=new BroadcastChannel(channelName);
  channel.onmessage=refresh;
  return ()=>channel.close();
}

export async function completeKiteLogin() {
  const query=new URLSearchParams(location.search);
  if (!query.has('tf_kite') && !query.has('request_token')) return;
  history.replaceState(null,'',location.pathname);
  if (document.querySelector('meta[name="tradeforge-preview"]')) return;

  const venue=readDeskSetting('tradeforge.workspace.india-exchange')==='BSE'?'BSE':'NSE';
  saveDeskSetting('tf.desk.'+venue,'Settings');
  kiteReturn='Kite sign-in was cancelled or incomplete. Start again from Settings.';
  if (!query.has('tf_kite') || query.getAll('tf_kite').length!==1 ||
      query.getAll('request_token').length>1) return;
  const root=document.getElementById('root');
  if(root) {
    const status=document.createElement('p');
    status.setAttribute('role','status');
    status.style.cssText='padding:24px;font:16px system-ui';
    status.textContent='Completing Kite sign-in and checking NSE and BSE quotes…';
    root.replaceChildren(status);
  }
  const token=query.get('status')==='success' ? query.get('request_token') : null;
  try {
    const response=await fetch('/research/api/markets/kite/session',{
      method:'POST', headers:{'Content-Type':'application/json'}, cache:'no-store',
      referrerPolicy:'no-referrer', redirect:'error', signal:AbortSignal.timeout(45000),
      body:JSON.stringify({state:query.get('tf_kite'),request_token:token}),
    });
    const data=await response.json();
    if (response.ok) kiteReturn=data.probe_failed
      ?'Signed in to Kite. The quote check failed. Use Check connection to try again.':'Connected';
    else if (token) {
      kiteReturn=typeof data.detail==='string'?data.detail:'Kite sign-in failed. Sign in again.';
    }
  } catch {
    kiteReturn='Could not confirm the Kite session. Check the connection before retrying.';
  } finally {
    notifyKiteChange();
  }
}
