import {HardDrive,Bot,Activity,LayoutDashboard,ListFilter,Target,BrainCircuit,FlaskConical,FileCheck2,BookOpen,Database,Settings} from 'lucide-react';

export type Section='overview'|'terminal'|'signals'|'plans'|'ai'|'agents'|'collection'|'lab'|'builder'|'journal'|'data'|'settings';
export const menu:{id:Section;name:string;icon:typeof Activity}[]=[
  {id:'overview',name:'Overview',icon:LayoutDashboard},
  {id:'terminal',name:'Market Terminal',icon:Activity},
  {id:'signals',name:'Signal Explorer',icon:ListFilter},
  {id:'plans',name:'Trade Planner',icon:Target},
  {id:'ai',name:'AI Review Center',icon:BrainCircuit},
  {id:'agents',name:'Agents',icon:Bot},
  {id:'collection',name:'AI Data Center',icon:HardDrive},
  {id:'lab',name:'Strategy Lab',icon:FlaskConical},
  {id:'builder',name:'Strategy Builder',icon:FileCheck2},
  {id:'journal',name:'Learning Journal',icon:BookOpen},
  {id:'data',name:'Data Library',icon:Database},
  {id:'settings',name:'Settings',icon:Settings}
];
