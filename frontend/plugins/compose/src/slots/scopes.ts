import { PLUGIN_PERMISSION_SCOPES, type ChildPluginPermissionScope } from "@/lib/permissions/slots";
import { listConversationsOfOwner } from "@/plugins/compose/src/client";
import { COMPOSE_PLUGIN_NAME } from "@/plugins/compose/src/constants";

const listConversationObjects: ChildPluginPermissionScope["listObjects"] = async (
  token,
  ownerId,
) => {
  const conversations = await listConversationsOfOwner(token, Number(ownerId));
  return conversations.map(({ id, title }) => ({ id, name: title ?? "" }));
};

// A conversation is picked by its owner first, then from that owner's conversations.
PLUGIN_PERMISSION_SCOPES.set(COMPOSE_PLUGIN_NAME, [
  { name: "conversation", parent: "user", listObjects: listConversationObjects },
]);
