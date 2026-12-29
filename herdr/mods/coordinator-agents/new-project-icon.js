// The icon that a project gets when it is created from the New project menu.

import { setShared, shared } from "herdr";

const WANTED = "space.icon-for-new";

export const wantsIcon = () => shared(WANTED) ?? true;
export const setWantsIcon = (isWanted) => setShared(WANTED, isWanted);
