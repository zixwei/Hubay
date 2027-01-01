// Hubay #342 硬化: 单一纯函数裁决管线 (设计 v1-v1.4 + wuse 有条件定版 C1-C4)。
// 纯函数: 无 IO、无时钟、无随机。采集/执行/落盘在管线外, 本模块只裁决与声明 fallback。
// 出处编号: v1 §1.3 A0-A10、v1.1 N1-N7、v1.2 M1/S1-S3、v1.3 M1-1..M1-3/S3-1、
// v1.4 M1-1b clearedStamp 水位、wuse 定版条件 C2/C3。冲突以新版为准。

part 'connector_sync_pipeline_models.dart';
part 'connector_sync_pipeline_input.dart';
part 'connector_sync_pipeline_actions.dart';
part 'connector_sync_pipeline_helpers.dart';
part 'connector_sync_pipeline_adjudicate.dart';
part 'connector_sync_pipeline_repush.dart';
part 'connector_sync_pipeline_no_intent.dart';
part 'connector_sync_pipeline_veto.dart';
