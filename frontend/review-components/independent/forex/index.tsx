import {Investigate,type Subject,type Desk} from '../Investigate';
export function ForexReview({subject,desk}:{subject:Subject;desk:Desk}) {
  return <Investigate market="FX" subject={subject} desk={desk}/>;
}
