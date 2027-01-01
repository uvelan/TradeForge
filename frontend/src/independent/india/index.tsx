import {Investigate,type Subject,type Desk} from '../Investigate';
export function IndiaReview({subject,desk}:{subject:Subject;desk:Desk}) {
  return <Investigate market="INDIA" subject={subject} desk={desk}/>;
}
