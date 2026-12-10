
from framework.config.settings import settings
from framework.utilities.logger import get_logger


logger = get_logger(__name__)


class MetadataService:

    def __init__(self, sf_client):

        self.sf_client = sf_client

        # Cache metadata during the current test execution
        self._metadata_cache = {}

        logger.info("Metadata service initialized")

    # --------------------------------------------------
    # Retrieve object metadata
    # --------------------------------------------------

    def get_object_metadata(self, object_name):

        if object_name in self._metadata_cache:

            logger.info(
                "Returning cached metadata for %s",
                object_name
            )

            return self._metadata_cache[object_name]

        endpoint = (
            f"/services/data/{settings.api_version}"
            f"/sobjects/{object_name}/describe"
        )

        logger.info(
            "Retrieving metadata for Salesforce object: %s",
            object_name
        )

        response = self.sf_client.get(endpoint)
        response.raise_for_status()

        metadata = response.json()

        self._metadata_cache[object_name] = metadata

        logger.info(
            "Metadata retrieved and cached for %s",
            object_name
        )

        return metadata

    # --------------------------------------------------
    # Retrieve individual field metadata
    # --------------------------------------------------

    def get_field(self, object_name, field_api_name):

        metadata = self.get_object_metadata(object_name)

        for field in metadata.get("fields", []):

            if field["name"] == field_api_name:
                return field

        raise ValueError(
            f"Field '{field_api_name}' not found "
            f"on Salesforce object '{object_name}'"
        )

    # --------------------------------------------------
    # Retrieve picklist values
    # --------------------------------------------------

    def get_picklist_values(self, object_name, field_api_name):

        field = self.get_field(
            object_name,
            field_api_name
        )

        if field["type"] not in ["picklist", "multipicklist"]:

            raise ValueError(
                f"Field '{field_api_name}' is not a picklist"
            )

        return [
            item["value"]
            for item in field.get("picklistValues", [])
            if item.get("active", False)
        ]


    # --------------------------------------------------
    # Clear metadata cache
    # --------------------------------------------------

    def clear_cache(self):

        self._metadata_cache.clear()

        logger.info("Salesforce metadata cache cleared")
