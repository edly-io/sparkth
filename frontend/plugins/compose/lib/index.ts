/**
 * Compose's public surface: the only part of Compose another plugin may import.
 *
 * It offers the attachment slot, through which a plugin adds a place Compose's attach menu can
 * pick documents from, and the proposed-call slot, through which a plugin shows a proposed call
 * of its own tool its own way.
 */
export {
  ATTACHMENT_SOURCES,
  type AttachedDocument,
  type AttachmentPickerProps,
  type AttachmentSource,
} from "@/plugins/compose/src/slots/attachments";
export {
  PROPOSED_CALL_VIEWS,
  type ProposedCallView,
  type ProposedCallViewProps,
} from "@/plugins/compose/src/slots/proposedCalls";
