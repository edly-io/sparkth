import { SCOPE_OBJECT_SOURCES, type ScopeObjectSource } from "@/lib/permissions/slots";
import { listConversationsOfOwner } from "@/plugins/compose/src/client";
import { COMPOSE_PLUGIN_NAME } from "@/plugins/compose/src/constants";

const listConversationObjects: ScopeObjectSource["listObjects"] = async (token, ownerId) => {
  const conversations = await listConversationsOfOwner(token, Number(ownerId));
  return conversations.map(({ id, title }) => ({ id, name: title ?? "" }));
};

// A conversation is picked by its owner first, then from that owner's conversations.
SCOPE_OBJECT_SOURCES.set(COMPOSE_PLUGIN_NAME, [
  { scope: "conversation", parent: "user", listObjects: listConversationObjects },
]);
