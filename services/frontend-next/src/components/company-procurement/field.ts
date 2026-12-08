import { FIELD } from "@/components/cabinet/sections";
import {
  BTN_LINE as LINE,
  BTN_LINK as LINK,
  BTN_PRIMARY as PRIMARY,
} from "@/components/expert-procurement/ui";

const TARGET = "pointer-coarse:min-h-11 pointer-coarse:min-w-11";

export const INPUT = `${FIELD} ${TARGET} pointer-coarse:text-base`;
export const BTN_LINE = `${LINE} ${TARGET}`;
export const BTN_LINK = `${LINK} ${TARGET}`;
export const BTN_PRIMARY = `${PRIMARY} ${TARGET}`;
