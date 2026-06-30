"""
aws_face_service.py
Cloud face recognition using AWS Rekognition.
Free tier: 5,000 calls/month for 12 months.
"""

import traceback
import boto3
from botocore.exceptions import ClientError


class AWSFaceService:
    COLLECTION_ID = "attendance-demo"

    def __init__(self, aws_access_key: str, aws_secret_key: str, region: str = "us-east-1"):
        self.client = boto3.client(
            "rekognition",
            aws_access_key_id=aws_access_key,
            aws_secret_access_key=aws_secret_key,
            region_name=region,
        )
        self._ensure_collection()

    # ------------------------------------------------------------------ #
    #  Collection setup                                                    #
    # ------------------------------------------------------------------ #
    def _ensure_collection(self):
        try:
            self.client.describe_collection(CollectionId=self.COLLECTION_ID)
            print(f"✅  Rekognition collection '{self.COLLECTION_ID}' exists")
        except ClientError as e:
            code = e.response["Error"]["Code"]
            if code == "ResourceNotFoundException":
                self.client.create_collection(CollectionId=self.COLLECTION_ID)
                print(f"✅  Rekognition collection '{self.COLLECTION_ID}' created")
            else:
                raise

    # ------------------------------------------------------------------ #
    #  Register — index a face into the collection                        #
    # ------------------------------------------------------------------ #
    def index_face(self, person_id: str, name: str, image_bytes: bytes) -> dict:
        """
        Upload a face photo to AWS Rekognition.
        Returns {"success": True, "face_id": ...} or {"success": False, "error": ...}
        """
        try:
            # ExternalImageId stores person_id and name together (no spaces allowed)
            safe_name = name.replace(' ', '_')
            external_id = f"{person_id}--{safe_name}"

            response = self.client.index_faces(
                CollectionId=self.COLLECTION_ID,
                Image={"Bytes": image_bytes},
                ExternalImageId=external_id,
                MaxFaces=1,
                DetectionAttributes=[],
                QualityFilter="NONE",   # NONE = accept any quality (better for demo)
            )

            records = response.get("FaceRecords", [])
            if not records:
                # Check if face was rejected due to quality
                rejected = response.get("UnindexedFaces", [])
                reason = ""
                if rejected:
                    reasons = rejected[0].get("Reasons", [])
                    reason = f" Reason: {', '.join(reasons)}" if reasons else ""
                return {
                    "success": False,
                    "error": f"No face detected in the photo. Please use a clear, well-lit, front-facing photo.{reason}"
                }

            face_id = records[0]["Face"]["FaceId"]
            return {"success": True, "face_id": face_id}

        except ClientError as e:
            traceback.print_exc()
            code = e.response["Error"]["Code"]
            msg  = e.response["Error"]["Message"]
            return {"success": False, "error": f"AWS error ({code}): {msg}"}

        except Exception as e:
            traceback.print_exc()
            return {"success": False, "error": str(e)}

    # ------------------------------------------------------------------ #
    #  Identify — search collection for a matching face                   #
    # ------------------------------------------------------------------ #
    def search_face(self, image_bytes: bytes, threshold: float = 80.0) -> dict:
        """
        Search the collection for a face in image_bytes.
        Returns one of:
          {"status": "no_face"}
          {"status": "unknown"}
          {"status": "recognised", "person_id", "name", "confidence"}
        """
        try:
            response = self.client.search_faces_by_image(
                CollectionId=self.COLLECTION_ID,
                Image={"Bytes": image_bytes},
                MaxFaces=1,
                FaceMatchThreshold=threshold,
            )

            matches = response.get("FaceMatches", [])
            if not matches:
                return {"status": "unknown"}

            best        = matches[0]
            similarity  = round(best["Similarity"], 1)
            external_id = best["Face"]["ExternalImageId"]

            # Parse person_id|Name back from ExternalImageId
            parts     = external_id.split("--", 1)
            person_id = parts[0]
            name      = parts[1].replace("_", " ") if len(parts) > 1 else "Unknown"

            return {
                "status":     "recognised",
                "person_id":  person_id,
                "name":       name,
                "confidence": similarity,
            }

        except ClientError as e:
            code = e.response["Error"]["Code"]
            # InvalidParameterException = no face found in the query image
            if code == "InvalidParameterException":
                return {"status": "no_face"}
            traceback.print_exc()
            # Return unknown rather than crash — keeps camera client running
            return {"status": "unknown"}

        except Exception as e:
            traceback.print_exc()
            return {"status": "unknown"}
