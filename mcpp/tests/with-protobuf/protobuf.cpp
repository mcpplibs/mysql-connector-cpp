// Linked into the consumer beside the index's protobuf: the connector's private
// protobuf-lite must not collide with it.
#include <google/protobuf/any.pb.h>

#include <string>

namespace {
[[maybe_unused]] const std::string index_protobuf = google::protobuf::Any().DebugString();
}
