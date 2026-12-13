import { useId } from "react";

import { cx, IconButton } from "@/ui/base";
import { MinusIcon, PlusIcon } from "@/ui/icons";

import styles from "./Slider.module.css";

export interface SliderProps {
  /** Sichtbare Beschriftung vor dem Wert, etwa „Schrift“. */
  label: string;
  /** Name für Screenreader und die Knöpfe, etwa „Schrift: Produktname“. */
  name: string;
  value: number;
  min: number;
  max: number;
  step: number;
  /** Der Wert als Text, sichtbar und für Screenreader, etwa „4,2 mm“. */
  format: (value: number) => string;
  onChange: (value: number) => void;
  className?: string;
}

/**
 * Ein Regler mit sichtbarer Beschriftung und Wert („Schrift 4,2 mm“), seit 0.8.0 für Schrift und
 * QR-Code. Minus und Plus gehen genau einen Schritt: Am Handy trifft der Finger auf dem Regler nicht
 * jede der 51 Stufen der Schrift.
 */
export function Slider({ label, name, value, min, max, step, format, onChange, className }: SliderProps) {
  const id = useId();
  const text = format(value);
  // Zehntel genügen (Schritte von 0,2 mm); so bleibt kein Rest der Gleitkommarechnung im Wert.
  const move = (next: number) => onChange(Math.min(max, Math.max(min, Math.round(next * 10) / 10)));
  return (
    <div className={cx(styles.slider, className)}>
      <label htmlFor={id} className={styles.label}>
        <span>{label}</span>
        <output htmlFor={id} className={styles.value}>
          {text}
        </output>
      </label>
      <div className={styles.row}>
        <IconButton label={`Kleiner: ${name}`} size="sm" disabled={value <= min} onClick={() => move(value - step)}>
          <MinusIcon />
        </IconButton>
        <input
          id={id}
          className={styles.range}
          type="range"
          min={min}
          max={max}
          step={step}
          value={value}
          aria-label={name}
          aria-valuetext={text}
          onChange={(event) => move(Number(event.target.value))}
        />
        <IconButton label={`Größer: ${name}`} size="sm" disabled={value >= max} onClick={() => move(value + step)}>
          <PlusIcon />
        </IconButton>
      </div>
    </div>
  );
}
