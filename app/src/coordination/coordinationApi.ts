import { ApiClient } from '../api/client';
import {
  ApprovalDecisionResponse,
  ApprovalOverrideRequest,
  CoordinationTaskDetailResponse,
  CoordinationTrackingResponse,
  ENDPOINTS,
  Endpoint,
  EscalationActionRequest,
  EscalationListResponse,
  EscalationRaiseRequest,
  EscalationRaiseResponse,
  EscalationResponse,
  EscalationStatusRequest,
  NudgeRequest,
  NudgeResponse,
  approvalOverridePath,
  coordinationTaskPath,
  escalationActionPath,
  escalationPath,
  escalationStatusPath,
} from '../api/contract';
import { ApiError } from '../api/errors';
import {
  isApprovalDecisionResponse,
  isCoordinationTaskDetailResponse,
  isCoordinationTrackingResponse,
  isEscalationListResponse,
  isEscalationRaiseResponse,
  isEscalationResponse,
  isNudgeResponse,
} from '../api/validators';

/**
 * FCO-only coordination reads and explicit actions (SPEC §5.2-§5.5).
 *
 * The backend is authoritative: it re-checks the FCO role, item eligibility
 * and the nudge cooldown, and it records every status/action. These methods
 * only transport and validate the committed response shapes.
 */
export interface CoordinationApi {
  tracking(token: string): Promise<CoordinationTrackingResponse>;
  taskDetail(
    token: string,
    taskId: number,
  ): Promise<CoordinationTaskDetailResponse>;
  overrideApproval(
    token: string,
    requestId: number,
    body: ApprovalOverrideRequest,
    idempotencyKey: string,
  ): Promise<ApprovalDecisionResponse>;
  nudge(
    token: string,
    body: NudgeRequest,
    idempotencyKey: string,
  ): Promise<NudgeResponse>;
  raiseEscalation(
    token: string,
    body: EscalationRaiseRequest,
    idempotencyKey: string,
  ): Promise<EscalationRaiseResponse>;
  escalations(token: string): Promise<EscalationListResponse>;
  escalation(token: string, escalationId: number): Promise<EscalationResponse>;
  updateEscalationStatus(
    token: string,
    escalationId: number,
    body: EscalationStatusRequest,
    idempotencyKey: string,
  ): Promise<EscalationResponse>;
  addEscalationAction(
    token: string,
    escalationId: number,
    body: EscalationActionRequest,
    idempotencyKey: string,
  ): Promise<EscalationResponse>;
}

export class HttpCoordinationApi implements CoordinationApi {
  constructor(private readonly client: ApiClient) {}

  async tracking(token: string): Promise<CoordinationTrackingResponse> {
    const response = await this.client.get<unknown>(
      ENDPOINTS.coordinationTracking,
      { token },
    );
    if (!isCoordinationTrackingResponse(response)) {
      throw new ApiError('unexpected_body');
    }
    return response;
  }

  async taskDetail(
    token: string,
    taskId: number,
  ): Promise<CoordinationTaskDetailResponse> {
    const endpoint = {
      ...ENDPOINTS.coordinationTaskDetail,
      path: coordinationTaskPath(taskId),
    } as Endpoint;
    const response = await this.client.get<unknown>(endpoint, { token });
    if (!isCoordinationTaskDetailResponse(response)) {
      throw new ApiError('unexpected_body');
    }
    return response;
  }

  async overrideApproval(
    token: string,
    requestId: number,
    body: ApprovalOverrideRequest,
    idempotencyKey: string,
  ): Promise<ApprovalDecisionResponse> {
    const endpoint = {
      ...ENDPOINTS.approvalOverride,
      path: approvalOverridePath(requestId),
    } as Endpoint;
    const response = await this.client.post<unknown>(endpoint, {
      token,
      body,
      idempotencyKey,
    });
    if (!isApprovalDecisionResponse(response)) {
      throw new ApiError('unexpected_body');
    }
    return response;
  }

  async nudge(
    token: string,
    body: NudgeRequest,
    idempotencyKey: string,
  ): Promise<NudgeResponse> {
    const response = await this.client.post<unknown>(ENDPOINTS.coordinationNudge, {
      token,
      body,
      idempotencyKey,
    });
    if (!isNudgeResponse(response)) {
      throw new ApiError('unexpected_body');
    }
    return response;
  }

  async raiseEscalation(
    token: string,
    body: EscalationRaiseRequest,
    idempotencyKey: string,
  ): Promise<EscalationRaiseResponse> {
    const response = await this.client.post<unknown>(ENDPOINTS.escalationRaise, {
      token,
      body,
      idempotencyKey,
    });
    if (!isEscalationRaiseResponse(response)) {
      throw new ApiError('unexpected_body');
    }
    return response;
  }

  async escalations(token: string): Promise<EscalationListResponse> {
    const response = await this.client.get<unknown>(ENDPOINTS.escalationList, {
      token,
    });
    if (!isEscalationListResponse(response)) {
      throw new ApiError('unexpected_body');
    }
    return response;
  }

  async escalation(
    token: string,
    escalationId: number,
  ): Promise<EscalationResponse> {
    const endpoint = {
      ...ENDPOINTS.escalationRead,
      path: escalationPath(escalationId),
    } as Endpoint;
    const response = await this.client.get<unknown>(endpoint, { token });
    if (!isEscalationResponse(response)) {
      throw new ApiError('unexpected_body');
    }
    return response;
  }

  async updateEscalationStatus(
    token: string,
    escalationId: number,
    body: EscalationStatusRequest,
    idempotencyKey: string,
  ): Promise<EscalationResponse> {
    const endpoint = {
      ...ENDPOINTS.escalationStatus,
      path: escalationStatusPath(escalationId),
    } as Endpoint;
    const response = await this.client.post<unknown>(endpoint, {
      token,
      body,
      idempotencyKey,
    });
    if (!isEscalationResponse(response)) {
      throw new ApiError('unexpected_body');
    }
    return response;
  }

  async addEscalationAction(
    token: string,
    escalationId: number,
    body: EscalationActionRequest,
    idempotencyKey: string,
  ): Promise<EscalationResponse> {
    const endpoint = {
      ...ENDPOINTS.escalationAction,
      path: escalationActionPath(escalationId),
    } as Endpoint;
    const response = await this.client.post<unknown>(endpoint, {
      token,
      body,
      idempotencyKey,
    });
    if (!isEscalationResponse(response)) {
      throw new ApiError('unexpected_body');
    }
    return response;
  }
}
