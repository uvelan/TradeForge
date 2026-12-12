import {useId, useState, type ComponentPropsWithRef, type FocusEvent, type FormEvent, type InputEvent} from 'react';
import {Search, X} from 'lucide-react';

type FieldElement = HTMLInputElement | HTMLSelectElement | HTMLTextAreaElement;
type FieldOptions = {density?: 'compact' | 'large'; error?: string};
type InputProps = ComponentPropsWithRef<'input'> & FieldOptions;
type SelectProps = ComponentPropsWithRef<'select'> & FieldOptions;
type AreaProps = ComponentPropsWithRef<'textarea'> & FieldOptions;

function useField<T extends FieldElement>(props: FieldOptions & {
  className?: string;
  value?: unknown;
  onBlur?: (event: FocusEvent<T>) => void;
  onInput?: (event: InputEvent<T>) => void;
  onInvalid?: (event: FormEvent<T>) => void;
  'aria-invalid'?: InputProps['aria-invalid'];
  'aria-describedby'?: string;
}) {
  const hintId = useId();
  const [feedback, setFeedback] = useState<{value: string; message: string}>();
  const message = props.error || (feedback && (props.value === undefined || String(props.value) === feedback.value) ? feedback.message : '');
  function validate(element: T) {
    setFeedback(element.validity.valid ? undefined : {value: element.value, message: element.validationMessage});
  }
  return {
    attributes: {
      className: ['tf-control', props.className].filter(Boolean).join(' '),
      'data-density': props.density,
      'aria-invalid': message ? true : props['aria-invalid'],
      'aria-describedby': [props['aria-describedby'], message && hintId].filter(Boolean).join(' ') || undefined,
      onBlur(event: FocusEvent<T>) { validate(event.currentTarget); props.onBlur?.(event); },
      onInput(event: InputEvent<T>) {
        if (feedback) validate(event.currentTarget);
        props.onInput?.(event);
      },
      onInvalid(event: FormEvent<T>) { validate(event.currentTarget); props.onInvalid?.(event); },
    },
    hint: message ? <span className="tf-field-error" id={hintId}>{message}</span> : null,
  };
}

export function Input({error, density, ...props}: InputProps) {
  const field = useField<HTMLInputElement>({...props, error, density});
  return <><input {...props} {...field.attributes}/>{field.hint}</>;
}

export function SelectControl({error, density, ...props}: SelectProps) {
  const field = useField<HTMLSelectElement>({...props, error, density});
  return <><select {...props} {...field.attributes}/>{field.hint}</>;
}

export function Textarea({error, density, ...props}: AreaProps) {
  const field = useField<HTMLTextAreaElement>({...props, error, density});
  return <><textarea {...props} {...field.attributes}/>{field.hint}</>;
}

type SearchProps = Omit<InputProps, 'onChange' | 'value'> & {
  label?: string;
  value: string;
  onValueChange: (value: string) => void;
};

export function SearchInput({label, id, value, onValueChange, type = 'search', ...props}: SearchProps) {
  const generatedId = useId();
  const inputId = id ?? generatedId;
  const field = <span className="tf-search">
    <Search size={16} aria-hidden="true"/>
    <Input {...props} id={inputId} type={type} value={value} onChange={event => onValueChange(event.target.value)}/>
    {value && <button className="tf-search-clear" type="button" aria-label="Clear search" aria-controls={inputId}
      disabled={props.disabled || props.readOnly} onMouseDown={event => event.preventDefault()}
      onClick={event => {
        event.currentTarget.parentElement?.querySelector('input')?.focus();
        onValueChange('');
      }}><X size={14} aria-hidden="true"/></button>}
  </span>;
  return label ? <span className="tf-field"><label htmlFor={inputId}>{label}</label>{field}</span> : field;
}
