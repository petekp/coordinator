// Dragging a row of the projects list to a new place: a project among the projects on its machine,
// or a session among its siblings. `list` is the ProjectsList, which holds the folds.

import { div } from "gpui-kit";
import { run } from "herdr";
import { dropPlace } from "./project-rows.js";

const START_DISTANCE = 4;

export class RowDrag {
  constructor(list) {
    this.list = list;
    this.clear();
  }

  clear() {
    this.pressed = null;
    this.isMoving = false;
    this.place = null;
  }

  // Lets a row be dragged and dropped on, and draws the line where the dragged one would land.
  attach(el, t, row) {
    const isDragged = this.isMoving && this.pressed.node.id === row.node.id;
    const isTarget = this.place?.over === row.node.id;
    return el
      .on_mouse_down("left", (e) => {
        this.clear();
        this.justDropped = false;
        this.pressed = row;
        this.from = e.position.y;
      })
      .on_mouse_move((e, cx) => this.moveOver(row, e, cx))
      .on_mouse_up("left", (_e, cx) => this.drop(cx))
      .when(isDragged, (el) => el.opacity(0.5))
      .when(isTarget, (el) => el.child(div().absolute().left(0).right(0).h(2).bg(t.accent)
        .when(this.place?.isAfter === true, (line) => line.bottom(0))
        .when(this.place?.isAfter !== true, (line) => line.top(0))));
  }

  moveOver(row, e, cx) {
    if (!this.pressed) return;
    const wasReleasedElsewhere = e.pressed_button !== "left";
    if (wasReleasedElsewhere) {
      this.clear();
      cx.notify();
      return;
    }
    if (!this.isMoving && Math.abs(e.position.y - this.from) < START_DISTANCE) return;
    const place = dropPlace(this.pressed, row, this.list.hand);
    const isSame = this.isMoving && place?.over === this.place?.over;
    this.isMoving = true;
    this.place = place;
    if (!isSame) cx.notify();
  }

  drop(cx) {
    const { place } = this;
    if (this.isMoving) this.justDropped = true;
    this.clear();
    if (place) run(place.command, place.args);
    cx.notify();
  }

  // The click that ends a drag on the row it started from opens nothing.
  takeClick() {
    const wasDrag = this.justDropped === true;
    this.justDropped = false;
    return !wasDrag;
  }
}
